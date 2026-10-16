#!/usr/bin/env next

/* simple dummy workflow for testing openbis uploading
* meshing - simulating - postprocessing --> convergence plot

*/

params.meshes = "mesh_1,mesh_2,mesh_3,mesh_4,mesh_5"
params.outdir = "results"

/*
 * IMPORTANT:
 * Every input file = own param 
 * in that way local files are copied and named with relative pathes in the ROC-Crate, insteadt of absolute `file://`
 * requires nf-prov >= 1.8.0
 */
params.meshing_script        = "${projectDir}/scripts/meshing.py"
params.sim_script            = "${projectDir}/scripts/simulation.py"
params.postprocessing_script = "${projectDir}/scripts/postprocessing.py"
params.plot_script           = "${projectDir}/scripts/convergence_plot.py"

params.mesh1_input = "${projectDir}/inputs/mesh_1/input.yaml"
params.mesh2_input = "${projectDir}/inputs/mesh_2/input.yaml"
params.mesh3_input = "${projectDir}/inputs/mesh_3/input.yaml"
params.mesh4_input = "${projectDir}/inputs/mesh_4/input.yaml"
params.mesh5_input = "${projectDir}/inputs/mesh_5/input.yaml"

process GenerateMesh {
    tag "$name"
    conda "${projectDir}/envs/dummy.yml"
    publishDir path: { "${params.outdir}/${name}" }, mode: 'copy'

    input:
    tuple val(name), path(input_yaml)
    path script

    output:
    tuple val(name), path('output_mesh.yaml'), path('mesh.msh'), emit: meshed
    path 'log_mesh.log', emit: log

    script:
    """
    python ${script} ${input_yaml} output_mesh.yaml mesh.msh > log_mesh.log 2>&1
    """
}

process RunSimulation {
    tag "$name"
    conda "${projectDir}/envs/dummy.yml"
    publishDir path: { "${params.outdir}/${name}" }, mode: 'copy'

    input:
    tuple val(name), path(mesh_yaml), path(mesh_file)
    path script

    output:
    tuple val(name), path('output_sim.yaml'), path('sim.xdmf'), emit: simulated
    path 'log_sim.log', emit: log

    script:
    """
    python ${script} ${mesh_yaml} ${mesh_file} output_sim.yaml sim.xdmf > log_sim.log 2>&1
    """
}

process PostProcessing {
    tag "$name"
    conda "${projectDir}/envs/dummy.yml"
    publishDir path: { "${params.outdir}/${name}" }, mode: 'copy'

    input:
    tuple val(name), path(sim_yaml), path(sim_file)
    path script

    output:
    tuple val(name), path('output_post.yaml'), emit: postprocessed
    path 'log_post.log', emit: log

    script:
    """
    python ${script} ${sim_yaml} ${sim_file} output_post.yaml > log_post.log 2>&1
    """
}

process ConvergencePlot {
    conda "${projectDir}/envs/dummy.yml"
    publishDir "${params.outdir}", mode: 'copy'

    /*
     * renaming `output_post.yaml` by staging
     */
    input:
    path post_files, stageAs: 'post_??.yaml'
    path script

    output:
    path 'convergence_plot.png', emit: plot
    path 'log_convergence_plot.log', emit: log

    script:
    """
    python ${script} --input ${post_files} --output convergence_plot.png > log_convergence_plot.log 2>&1
    """
}

workflow {

    meshing_script = file(params.meshing_script)
    simulation_script = file(params.sim_script)
    postprocessing_script = file(params.postprocessing_script)
    plot_script = file(params.plot_script)

    def mesh_input = [
        mesh_1: file(params.mesh1_input), mesh_2: file(params.mesh2_input),
        mesh_3: file(params.mesh3_input), mesh_4: file(params.mesh4_input),
        mesh_5: file(params.mesh5_input),
    ]
    mesh_inputs = Channel
        .fromList(params.meshes.tokenize(','))
        .map { name ->
            assert mesh_input.containsKey(name) : "params.meshes name '${name}' has no mesh*_input param"
            tuple(name, mesh_input[name])
        }

    GenerateMesh(mesh_inputs, meshing_script)
    RunSimulation(GenerateMesh.out.meshed, simulation_script)
    PostProcessing(RunSimulation.out.simulated, postprocessing_script)

    ConvergencePlot(
        PostProcessing.out.postprocessed.map { name, post_yaml -> post_yaml }.collect(),
        plot_script
    )
}

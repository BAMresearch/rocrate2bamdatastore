#!/usr/bin/env nextflow

/*
 * Nextflow port of ../snakemake_wf/Snakefile.
 *
 * Same dummy convergence study: five mesh configurations, each meshed ->
 * simulated -> post-processed, then one convergence plot over all five.
 * Same scripts/, same inputs/, same published layout under results/ — so the
 * run -> RO-Crate -> openBIS chain can be exercised against a second workflow
 * engine (IMPLEMENTATION_PLAN.md §14 / Phase 6).
 *
 * Nothing here is Fenics-specific; the scripts only shuffle YAML around.
 *
 * Rule -> process mapping, 1:1 with the Snakefile:
 *   GenerateMesh      <- rule GenerateMesh
 *   RunSimulation     <- rule RunSimulation
 *   PostProcessing    <- rule PostProcessing
 *   ConvergencePlot   <- rule Convergence_plot
 * (`rule all` has no Nextflow equivalent — the workflow block is the target.)
 */

params.meshes = "mesh_1,mesh_2,mesh_3,mesh_4,mesh_5"
params.outdir = "${projectDir}/results"

/*
 * Each process declares its script as a `path` input rather than calling it
 * from projectDir. That is deliberate: it makes the script an *input file* of
 * the step in the provenance graph, which is what the Snakefile's
 * `s = "scripts/....py"` input does too. Without it the scripts would not
 * appear in the RO-Crate at all.
 */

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
     * All five upstream files are named `output_post.yaml`, so staging them
     * under their own names would collide in one work directory. `stageAs`
     * with `??` renames them post_01.yaml … post_05.yaml on the way in. The
     * script takes an arbitrary `--input` list, so the staged names are
     * irrelevant — and the *published* names stay results/<mesh>/output_post.yaml.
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
    /*
     * `file(...)` (not `Channel.fromPath`) makes each script an implicit *value*
     * channel, so it can be consumed once per mesh. A queue channel would be
     * drained by the first task and the other four would never run.
     */
    meshing_script = file("${projectDir}/scripts/meshing.py")
    simulation_script = file("${projectDir}/scripts/simulation.py")
    postprocessing_script = file("${projectDir}/scripts/postprocessing.py")
    plot_script = file("${projectDir}/scripts/convergence_plot.py")

    // mesh_1 … mesh_5 -> (name, inputs/<name>/input.yaml), the Snakefile's {name} wildcard
    mesh_inputs = Channel
        .fromList(params.meshes.tokenize(','))
        .map { name -> tuple(name, file("${projectDir}/inputs/${name}/input.yaml")) }

    GenerateMesh(mesh_inputs, meshing_script)
    RunSimulation(GenerateMesh.out.meshed, simulation_script)
    PostProcessing(RunSimulation.out.simulated, postprocessing_script)

    ConvergencePlot(
        PostProcessing.out.postprocessed.map { name, post_yaml -> post_yaml }.collect(),
        plot_script
    )
}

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
params.outdir = "results"

/*
 * Every input file is declared as its own param. nf-prov >= 1.8.0 recognises a
 * param whose value is a single local file, copies it into the RO-Crate, and
 * gives it a *relative* `<param>/<basename>` @id — so no absolute `file://`
 * launch path leaks into the crate (which is what blocked the uploader; see
 * IMPLEMENTATION_PLAN.md §17.3). `nextflow_schema.json` declares them
 * `format: file-path` so the plugin classifies them by type, independent of
 * how the value happens to resolve at runtime.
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
     * drained by the first task and the other four would never run. The paths
     * come from params (above) so nf-prov records them as crate-relative inputs.
     */
    meshing_script = file(params.meshing_script)
    simulation_script = file(params.sim_script)
    postprocessing_script = file(params.postprocessing_script)
    plot_script = file(params.plot_script)

    // mesh_1 … mesh_5 -> (name, its own input.yaml param), the Snakefile's {name}
    // wildcard. Each input.yaml is a distinct param, so each gets a distinct
    // `<param>/input.yaml` @id in the crate rather than colliding on basename.
    // Only mesh_1..mesh_5 have an input param; a name in params.meshes outside that set has no
    // file and would otherwise fail later with an opaque null-path error, so reject it here.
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

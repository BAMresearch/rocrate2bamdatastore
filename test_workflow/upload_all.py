import os
from pybis import Openbis
import getpass
import yaml
import json

workflow_dir = os.path.abspath(os.path.join(os.getcwd()))

# current helper for output files because not explizitly included in metadata # hopefully in parser
output_files = {"Convergence_plot": ["tests/convergence_plot.png"],
                "GenerateMesh": ["tests/{name}/output_mesh.yaml", "tests/{name}/mesh.msh"],
                "RunSimulation": ["tests/{name}/output_sim.yaml", "tests/{name}/sim.xdmf"],
                "PostProcessing": ["tests/{name}/output_post.yaml"]
}

# helper function
def find_output_file(snakemake_data, out_temp):
    if "{name}" in out_temp:
        # replace wildcards by shellcmd
        shell = snakemake_data["shellcmd"].split(" ")
        for s in shell:
            if out_temp.split("/")[-1] in s:
                print('found match in shellcmd', s)
                out_temp = s
                break
    return out_temp

def create_structure(o, SPACE_name, PROJECT_name, COLLECTION_name):
    try: 
        project = o.get_project(PROJECT_name)
        print('project already exists', project)
    except ValueError:
        project = o.new_project(
            space=SPACE_name,
            code=PROJECT_name,
            description='This is a test project created via pybis'
        )
        project.save() 

    print(project.code, COLLECTION_name)
    col = o.get_collections(space=SPACE_name, project=project.code, code=COLLECTION_name)[0]
    if col == None:
        col = o.new_collection(
            code=COLLECTION_name,
            type='COLLECTION',
            project=f'/{SPACE_name}/{PROJECT_name}',
        )
        col.save()
    else:
        print('collection already exists', col)

def upload_data(o, snakemake_data, SPACE_name, PROJECT_name, COLLECTION_name, workflow_dir, output_files):
    ### inputs
    input_samples = []
    for input_file in snakemake_data['input_checksums']:
        # standard probs
        sample_props = {
            "$name": input_file,
            "$document": f"data_id: {snakemake_data['input_checksums'][input_file]}",
            "$show_in_project_overview": True
        }
        # if file is a yaml file
        if input_file.endswith('.yaml'):
            #print('yaml file, creating entry')
            # load yaml file and add to document
            with open(os.path.join(workflow_dir, input_file), 'r') as f:
                preview = yaml.safe_load(f) 
            
            sample_props["$document"] = f"data_id: {snakemake_data['input_checksums'][input_file]} \n preview: {preview}"
        
        #print(sample_props)

        # check if file is already uploaded
        search_result = o.get_samples(space=SPACE_name, collection=f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}', where={'$name': os.path.basename(input_file)})
        if not search_result:
            print(f"No sample found for {input_file}, creating new one")
            sample_i = o.new_sample(
                type = 'ENTRY',
                space = SPACE_name,
                collection = f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}',
                props = sample_props,
            )
            sample_i.save()

            #upload dataset:
            print("upload file", os.path.join(workflow_dir, input_file))
            if input_file.endswith('.png'):
                datasettype = 'ELN_PREVIEW'
            else:
                datasettype = 'RAW_DATA'
            dataset = o.new_dataset(
                type = datasettype, 
                collection = f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}', 
                object = sample_i, 
                files = [os.path.join(workflow_dir, input_file)] 
            )
            dataset.save()
        else:
            print(f"Sample found for {input_file}, checking properties")
            if len(search_result) > 1:
                print(f"Warning: multiple samples found for {input_file}, using the first one")
            sample_i = search_result[0]
            print('sample already exists', sample_i.code)
            # check properties and update if necessary
            if sample_i.props["$document"] != sample_props["$document"]:
                print(f"Updating sample {sample_i.code} document property")
                sample_i.props["$document"] = sample_props["$document"]
                sample_i.save()
            

        input_samples.append(sample_i)

    ###### outputs
    # how to find those from snakemake data? - workaround for now
    outs = output_files[snakemake_data["rule"]]
    samples_outs = []
    for out_i in outs:
        out_i = find_output_file(snakemake_data, out_i)

        sample_props = {
                "$name": out_i,
                "$document": "data_id: ...",
                "$show_in_project_overview": True
            }
        
        search_result = o.get_samples(space=SPACE_name, collection=f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}', where={'$name': out_i})
        if not search_result:
            print(f"No sample found for {out_i}, creating new one")
            input('check')
            sample_out = o.new_sample(
                type = 'ENTRY',
                space = SPACE_name,
                collection = f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}',
                props = sample_props,
                )
            sample_out.save()
            if out_i.endswith('.png'):
                datasettype = 'ELN_PREVIEW'
            else:
                datasettype = 'RAW_DATA'
            dataset = o.new_dataset(
                type = datasettype, 
                collection = f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}', 
                object = sample_out, 
                files = [os.path.join(workflow_dir, out_i)] 
                )
            dataset.save()

        else:
            print(f"Sample found for {out_i} will be used")
            if len(search_result) > 1:
                print(f"Warning: multiple samples found for {out_i}, using the first one")
            sample_out = search_result[0]
        
        samples_outs.append(sample_out)
    
    #### process should not yet be created one per each metadata set
    process = o.new_sample(
        type = 'TASK',
        space = SPACE_name,
        experiment = f'/{SPACE_name}/{PROJECT_name}/{COLLECTION_name}',
        props = {"$name": snakemake_data["rule"], "description": snakemake_data["shellcmd"], "responsible_person": "/BAM_GLOBAL/BAM_DATA/ARADERMA", "last_check": "2026-04-30", "check_interval": 30},
        parents = input_samples,
        children = samples_outs
    )
    process.save()

    return


if __name__ == "__main__":

    # Alle ZUSAMMEN FUNKTIONIERT AUS IRGENDEINEM GRUND NICHT RICHTIG GUT - insbesondere VERLINKUNG!!

    OPENBIS_URL='https://playground.datastore.bam.de/'
    OPENBIS_USERNAME='araderma'
    #OPENBIS_PASSWORD=your_password

    ## where to upload:
    SPACE_name = '7.7_ARADERMA'
    PROJECT_name = 'TEST_ALL_SNAKEMAKE'
    COLLECTION_name = 'CONVERGENCE_PLOT_01'
    #file_dict = "test_metadata"
    file_dict = ".snakemake/metadata"


    # login to obenbis:
    print('logging in to openbis')
    openbis = Openbis(OPENBIS_URL)
    openbis.login(OPENBIS_USERNAME, getpass.getpass(), save_token=True)

    # create structure if not already exists
    create_structure(openbis, SPACE_name, PROJECT_name, COLLECTION_name)

    # get all json files in file_dict
    #files = [os.path.join(workflow_dir, file_dict, f) for f in os.listdir(file_dict) if f.endswith('.json')]
    files = sorted(
        [os.path.join(workflow_dir, file_dict, f) for f in os.listdir(file_dict)],
        key=os.path.getmtime
    )
    #print('files', files)

    # uploading
    jobhashes = []
    for file_path in files:
        with open(file_path, "r") as f:
            snakemake_data = json.load(f)
        #print('uploading data for file', snakemake_data)
        
        jobhash = snakemake_data["job_hash"]
        if jobhash in jobhashes:
            print(f"Data for jobhash {jobhash} already uploaded, skipping")
            continue
        else:
            print(f"Uploading data for jobhash {jobhash}")
            jobhashes.append(jobhash)
            upload_data(openbis, snakemake_data, SPACE_name, PROJECT_name, COLLECTION_name, workflow_dir,  output_files)

        
        




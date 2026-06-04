import os
import sys
import yaml
import argparse
from pathlib import Path

if __name__ == "__main__":

    # read input
    parser = argparse.ArgumentParser(description='input configuration')
    parser.add_argument('input_file', help='Input YAML file')
    parser.add_argument('mesh_file', help='Input mesh file')
    parser.add_argument('output_file', help='Output YAML file')
    parser.add_argument('sim_file', help='Output simulation file')
    
    args = parser.parse_args()
    
    with open(args.input_file, 'r') as file:
        input = yaml.safe_load(file)
    
    print(input) 

    # create dummy simulation file with ending .xdmf
    with open(args.sim_file, 'w') as file:
        file.write("dummy simulation content")

    input["simulation"] = "done"
    with open(args.output_file, 'w') as file:
        yaml.dump(input, file)

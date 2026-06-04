import os
import sys
import yaml
import argparse
from pathlib import Path

if __name__ == "__main__":

    # read input
    parser = argparse.ArgumentParser(description='input configuration')
    parser.add_argument('input_file', help='Input YAML file')    
    parser.add_argument('sim_file', help='Input simulation file')
    parser.add_argument('output_file', help='Output YAML file')
    
    args = parser.parse_args()
    
    with open(args.input_file, 'r') as file:
        input = yaml.safe_load(file)
    
    print(input) 

    # generate dummy output for convergence study
    num_elements = input["num_elements"]
    input["disp"] = 1/num_elements * 0.1

    # write output
    input["postprocessing"] = "done"
    with open(args.output_file, 'w') as file:
        yaml.dump(input, file)

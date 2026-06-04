import os
import sys
import yaml
import argparse
from pathlib import Path
import matplotlib.pyplot as plt

if __name__ == "__main__":

    # read input
    parser = argparse.ArgumentParser(description='input configuration')
    parser.add_argument("--input", nargs="*", default=[], help="Input file list")
    parser.add_argument("--output", help="Output plot")
    args = parser.parse_args()

    files = []
    files.extend(args.input)

    # read files and extract num_elements and disp
    num_elements = []
    disp = []
    for file in files:
        with open(file, 'r') as f:
            data = yaml.safe_load(f)
            num_elements.append(data["num_elements"])
            disp.append(data["disp"])  

    print(disp, num_elements)
    # order num_elements and disp by num_elements
    num_elements, disp = zip(*sorted(zip(num_elements, disp)))

    # plot convergence
    plt.figure()
    plt.plot(num_elements, disp, marker='o')
    plt.xlabel('Number of elements')
    plt.ylabel('Displacement')
    # save figure
    plt.savefig(args.output)

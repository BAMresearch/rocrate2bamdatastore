## testing openbis stuff

for pure openbis/pybis use the env.yml enviroment
'''
conda env create -f env.yml
conda activate openbis
'''

for the bam-masterdata repo s. [tutorial](https://bamresearch.github.io/bam-masterdata/tutorials/getting_started/#your-first-bam-masterdata-experience)
(includes also pybis)
'''
conda create --name .venv python=3.10  # or any version 3.10 <= python <= 3.12
conda activate .venv
python -m pip install --upgrade pip
python -m pip install bam-masterdata
'''

for masterdata-parser-example s. [tuorial](https://bamresearch.github.io/bam-masterdata/howtos/parsing/create_new_parsers/#set-up-a-virtual-environment)
* don't push to main should be used as template
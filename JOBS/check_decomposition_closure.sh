#!/bin/bash
#SBATCH --account=rrg-gachon
#SBATCH --time=00:30:00
#SBATCH --mem=24G
#SBATCH --job-name=check_decomposition_closure
#SBATCH --output=/home/vdemeyer/TRACKING/KATJA/JOBS/OUTPUTS/check_decomposition_closure_%j.out

# Closure of the decomposition of Delta EE_cum|ETC (Eqs. 6-8) over the domain and at one grid point, with the
# fields of Figs. 4, 6, 9 and 10 (POSTPROCESSING/check_decomposition_closure.py). Arguments are passed to the
# script, e.g. --point 45.5 -73.6 (default: Montreal).

module load python/3.11 mpi4py/4.0.3 esmf scipy-stack/2024a geos proj
source /home/vdemeyer/py3/bin/activate

python /home/vdemeyer/TRACKING/KATJA/POSTPROCESSING/check_decomposition_closure.py "$@"

# Submit: sbatch /home/vdemeyer/TRACKING/KATJA/JOBS/check_decomposition_closure.sh [--point LAT LON]

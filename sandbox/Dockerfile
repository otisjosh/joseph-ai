FROM python:3.12-slim

# The sandbox runs with --read-only, --network none, and --user <host uid>.
# Install analysis packages into the image, not into the app environment.
RUN pip install --no-cache-dir pandas numpy matplotlib

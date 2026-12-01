# HARP on Cloud Run: the job, the console and the portal, from one image. Built from the folder `python pack_source.py --cloud`
# writes, where this file sits at the root:
#
#     gcloud builds submit harp_cloud_build --tag <image> --project <project>
#
# The code lives in /app and runs from there; the state (data, harp-library,
# harp-quarantine) is copied into /app at the start of each run by
# harp.cloudrun and copied back at the end. Nothing is kept in the image.

FROM python:3.13-slim

# Tesseract and Poppler: shipment advices that arrive as scans.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# The NGIS libraries, built as wheels from Michael's checkouts. Not on PyPI.
COPY cloud/wheels/ /tmp/wheels/
RUN pip install --no-cache-dir /tmp/wheels/*.whl && rm -rf /tmp/wheels

COPY . /app

# Editable, so the harp package resolves to /app - config paths and the
# packaged reference data are found relative to it.
RUN pip install --no-cache-dir -e ".[gcp,geo,ocr,pdf,xlsx,web]"

ENV PYTHONUNBUFFERED=1
# The job runs the entrypoint with its arguments. The two web services
# override the command (Terraform sets it):
#     python -m harp.web console        python -m harp.web portal
ENTRYPOINT ["python", "-m", "harp.cloudrun"]

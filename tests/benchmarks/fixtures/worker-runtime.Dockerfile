FROM python:3.14-slim@sha256:ce40764625a4ff50df3548277632e7f96c4e77fe75fa848aae9885476e7df5a4
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1
COPY tests/benchmarks/fixtures/worker-runtime-requirements.txt /tmp/execution-requirements.txt
RUN --network=none \
    --mount=type=bind,from=python-wheels,target=/python-wheels,readonly \
    --mount=type=bind,from=native-wheels,target=/native-wheels,readonly \
    python -c "import platform; assert tuple(map(int, platform.libc_ver()[1].split('.'))) >= (2,39)" \
    && cd /python-wheels && sha256sum --check checksums.sha256 \
    && cd /native-wheels && sha256sum --check checksums.sha256 \
    && python -m pip install --no-cache-dir --no-index --only-binary=:all: \
       --find-links=/python-wheels -r /tmp/execution-requirements.txt \
    && python -m pip install --no-cache-dir --no-index --no-deps \
       /native-wheels/py_alpha_lib-*.whl /native-wheels/nautilus_trader-*.whl \
    && python -m pip check \
    && python -c "import celery, pyarrow, alpha.factor; from nautilus_trader._libnautilus import attach_factor_family, replay_shared_inputs" \
    && rm /tmp/execution-requirements.txt
WORKDIR /opt/factortester/app
COPY server server
COPY tools tools
COPY sources sources
COPY traderesearch_data traderesearch_data
COPY scripts scripts
COPY tests tests
COPY settings.py ./
ARG FACTORTESTER_REVISION
ARG ALPHA_VENDOR_REVISION
ARG NAUTILUS_VENDOR_REVISION
RUN python -c "import os,re; from pathlib import Path; revision=os.environ['FACTORTESTER_REVISION']; assert re.fullmatch('[0-9a-f]{40}', revision); Path('.git').mkdir(); Path('.deployment-revision').write_text(revision+'\n')"
RUN python -c "import os,json; from pathlib import Path; [(Path(p).mkdir(),os.chown(p,1000,1000)) for p in ['/acceptance','/data-io','/shared-cache']]; Path('/opt/factortester/.settings').write_text(json.dumps({'data_dir':'/data','sqlite_db_path':'/acceptance/metadata.sqlite'}))"
LABEL org.opencontainers.image.revision="$FACTORTESTER_REVISION" \
      org.traderesearch.alpha.revision="$ALPHA_VENDOR_REVISION" \
      org.traderesearch.nautilus.revision="$NAUTILUS_VENDOR_REVISION" \
      org.traderesearch.runtime.role="isolated-execution-acceptance"
USER 1000:1000
ENTRYPOINT ["python"]
CMD ["-m", "tests.benchmarks.verify_execution_io", "--help"]

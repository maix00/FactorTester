# A qualified Linux runtime and a reviewed local wheel directory are required.
# This layer adds acceptance code only; it never compiles Alpha/Nautilus.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER root
COPY --from=acceptance-wheels / /tmp/acceptance-wheels/
RUN --network=none cd /tmp/acceptance-wheels \
    && sha256sum --check checksums.sha256 \
    && python -m pip install --no-index --find-links=. pytest==9.0.3 \
    && python -m pip check \
    && rm -rf /tmp/acceptance-wheels
COPY tests /opt/factortester/app/tests
WORKDIR /opt/factortester/app
USER 1000:1000
ENTRYPOINT ["python"]
CMD ["-m", "tests.benchmarks.verify_execution_io", "--help"]

FROM fedora:44

ENV MCP_PORT=8000 \
    MCP_HOST=0.0.0.0
WORKDIR /app

RUN dnf install -y python3 python3-pip systemd util-linux \
    && dnf clean all \
    && python3 -m pip install --break-system-packages fastmcp

COPY mcp-server.py ./

EXPOSE 8000
ENTRYPOINT ["python3", "/app/mcp-server.py"]

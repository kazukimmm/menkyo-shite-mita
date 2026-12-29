# 固まったコンテナを再起動する見張り役（api と同じ土台なので、ディスクは増えない）
FROM ghcr.io/astral-sh/uv:0.9.30-python3.12-bookworm-slim
COPY deploy/healer/heal.py /heal.py
CMD ["python", "-I", "/heal.py"]

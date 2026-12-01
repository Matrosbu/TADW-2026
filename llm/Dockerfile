# Etapa dl: el modelo se incorpora a la imagen para que el contenedor no necesite internet en runtime.
FROM alpine:3.20 AS dl
RUN apk add --no-cache curl
WORKDIR /tmp
RUN curl -fL --retry 3 -o model.gguf https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf && \
    echo "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e  model.gguf" | sha256sum -c -

# Se fija el digest de la imagen base y el sha256 del modelo para builds reproducibles.
FROM ghcr.io/ggml-org/llama.cpp:server@sha256:472fde764c6c0d48d76f6563aeef68fedb7bb3514b2e2b5b71997cae26412ccb
COPY --from=dl /tmp/model.gguf /models/model.gguf
# -c/-np usan contexto total 4096 repartido entre 2 ranuras.
# -t 4: con 8 hilos el host entra en sobre-suscripción y la generación cae ~10x.
# -fa: flash attention acelera la inferencia en CPU para este modelo.
CMD ["-m","/models/model.gguf","--host","0.0.0.0","--port","8080","-c","4096","-np","2","-t","4","-fa","on"]

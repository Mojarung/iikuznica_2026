import argparse
import os
from functools import lru_cache
from pathlib import Path

MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REPO = "Xenova/multilingual-e5-small"
MODEL_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MODEL_FILE = "onnx/model_quantized.onnx"
DIMENSIONS = 384


def model_path():
    base = Path(os.getenv("PREPARED_PATH", "prepared"))
    return Path(os.getenv("EMBEDDING_MODEL_PATH", base / "e5-small"))


@lru_cache(maxsize=1)
def embedding_model():
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType

    path = model_path()
    if not (path / MODEL_FILE).is_file():
        raise FileNotFoundError(f"Local embedding model is missing: {path}")
    if not any(model["model"] == MODEL_NAME for model in TextEmbedding.list_supported_models()):
        TextEmbedding.add_custom_model(
            model=MODEL_NAME, pooling=PoolingType.MEAN, normalization=True,
            sources=ModelSource(hf=MODEL_REPO), dim=DIMENSIONS, model_file=MODEL_FILE,
        )
    return TextEmbedding(model_name=MODEL_NAME, specific_model_path=str(path),
                         local_files_only=True, threads=2)


def vectors(texts, *, query=False):
    prefix = "query: " if query else "passage: "
    return embedding_model().embed([prefix + text for text in texts], batch_size=16)


def main():
    from huggingface_hub import snapshot_download

    parser = argparse.ArgumentParser(description="Prepare pinned local multilingual embedding weights")
    parser.add_argument("--path", type=Path, default=model_path())
    args = parser.parse_args()
    snapshot_download(
        MODEL_REPO, revision=MODEL_REVISION, local_dir=args.path,
        allow_patterns=[MODEL_FILE, "config.json", "tokenizer.json", "tokenizer_config.json",
                        "special_tokens_map.json"],
    )


if __name__ == "__main__":
    main()

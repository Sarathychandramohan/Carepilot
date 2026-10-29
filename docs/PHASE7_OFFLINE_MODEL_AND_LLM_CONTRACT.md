# Phase 7 Offline Model and LLM Contract

## Model provenance boundary

`data/manifests/offline_model_artifacts_v1.json` is a new operational manifest.
It does not amend frozen evaluation evidence. The embedding and NLI revisions are
approved local candidates for offline loading, but neither is asserted to be the
exact revision used in historical evaluation or Chroma construction.

Runtime classifier and NLI loaders accept only the manifest-approved absolute
snapshot paths, identities, revisions, and hashes. They never retry a model-hub
identifier. Classifier pickle files are deserialized only after all classifier
artifacts have passed SHA-256 verification.

## Metadata-only preflight

Run `python -m backend.scripts.offline_model_preflight`. It checks paths,
containment, identities, revisions, dimensions, label mapping, file hashes, and
the disabled retrieval gate. It does not import model libraries, deserialize
pickle/BM25, open Chroma, access PostgreSQL/Ollama, or use the network.

## LLM design choices

### Option A — require loopback Ollama (recommended)

Keep `OllamaClient`, make loopback Ollama an explicit required dependency, and
fail closed when `/api/tags` cannot confirm the pinned model/blob. Remove or
disable the currently unusable llama-cpp fallback. This is the smallest change
because the normal generation path already uses Ollama and the frozen evaluation
manifest records the expected Ollama model and blob digest.

### Option B — validated local GGUF

Make `llm_local_model_path` the sole llama-cpp source, require an absolute path,
add its size/hash to a new operational manifest, verify it before importing or
instantiating llama-cpp, and fail closed on absence or mismatch. This option is
currently blocked because the configured GGUF file is absent.

No LLM implementation was changed in Phase 7.

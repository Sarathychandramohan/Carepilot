# KB v5 Artifact Provenance and Errata

## Status

This document is an operational sidecar to the frozen KB v5 evidence. It does
not replace or modify any historical manifest, pre-registration record, or
artifact hash. The machine-readable record is
`data/manifests/kb_snapshot_v5_errata_v1.json`.

KB retrieval is **not authorized** and remains disabled.

## Frozen evidence

The following files remain historical freeze evidence and must stay
byte-for-byte unchanged:

- `data/manifests/kb_snapshot_v5.json`
- `docs/eval_manifest.json`
- `data/manifests/pillar_a_final_manifest.json`
- `docs/PILLAR_C_DECISIONS.md`

The original `kb_snapshot_v5.json` SHA-256 is
`04227833c5699492261d04a15ac2c5de652f7914a992caf29d2223a92bb31683`.

## Chunk-count erratum

The frozen snapshot's top-level `total_chunks` value is 9,327. The
authoritative logical value is **10,074 chunks from 1,045 documents**.

Evidence:

1. The 1,045 document entries are unique and their `chunk_count` values sum to
   10,074.
2. The same frozen file records `bm25_chunks: 10074`.
3. The BM25 payload contains 10,074 unique chunk IDs and an internal corpus
   size of 10,074.
4. An isolated copy of `carepilot_kb_v5` contains 10,074 unique chunk IDs.
5. The BM25 and Chroma ID sets are exactly equal, with no missing, extra, or
   duplicate IDs.
6. The 1,045 Chroma document IDs exactly equal the manifest document-ID set.

The discrepancy is therefore a stale aggregate field, not evidence of a
different logical corpus. The frozen field is retained to preserve its hash;
the sidecar supplies the corrected operational interpretation.

## Chroma binary provenance

The historical frozen Chroma SQLite SHA-256 is:

`4dd7e17a717f816ec4a49ace4fc7edf353a1abfb460610f0e22c875a95c15a3a`

The source SQLite hash observed during the approved Phase 3 isolation copy was:

`7f050a6ef7ff2530ac866c3e91b70d34f1280fb2c907b16f2665851c8e4da8fa`

These hashes differ. The current Chroma binary must not be described as
byte-identical to the historical frozen artifact. Isolated verification proved
logical corpus compatibility with BM25, but logical equality does not prove
historical binary identity.

The BM25 SHA-256 remains:

`1e6c4569754f565e6128a0969d0f19a2b87c5156fe28f457299d08c21053e333`

and matches the frozen record.

## Embedding provenance

Static configuration identifies `BAAI/bge-small-en-v1.5`, and all vectors
observed in the isolated v5 collection were 384-dimensional. The v5 collection
metadata itself does not record the embedding model ID.

A local Hugging Face cache snapshot was observed at revision
`5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Its static model and pooling
configuration both declare dimension 384. This cache entry is only a candidate
local artifact: it is not currently configured as the retrieval path, has no
approved complete hash inventory, and has not been proven to be the exact
revision used to build Chroma.

Before retrieval can be considered for enablement, an isolated preflight must:

1. Copy or designate an explicit immutable local snapshot directory.
2. Record the exact revision and a complete per-file SHA-256 inventory.
3. Verify required model, tokenizer, pooling, and normalization files.
4. Instantiate with `local_files_only=True` and outbound network access denied.
5. Confirm the sentence embedding dimension is 384 without downloading files.
6. Confirm query embeddings are finite and dimension-compatible with Chroma.

Model loading and inference were not performed while creating this erratum.

## Operational rules

- Keep `kb_retrieval_enabled = False` until separately authorized.
- Never rewrite frozen hash references to match a current artifact.
- Treat a binary hash mismatch as a provenance distinction even when logical
  IDs match.
- Use isolated copies for Chroma or BM25 verification.
- Fail closed if the explicit local embedding snapshot is absent, unloadable,
  or dimensionally incompatible.

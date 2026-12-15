# Stability Integration Report

## 1. Grounding Enforcement in Script Builder
- **Strict Exception Handling**: `tools/script_builder.py:verify_no_ungrounded_numbers` strictly enforces factual integrity with `raise ValueError(f"UNGROUNDED_FACTUAL_CLAIM:{','.join(ungrounded)}")`. Unreachable print statements and warning downgrades were removed.
- **Allowed Corpus Grounding**: When building from an investigative dossier, all textual fields and verified evidence are serialized into `source_corpus`.
- **Dossier Script Number Audit**: Audited freshly built dossier script against grounded facts; ungrounded list: `[]`.

## 2. Manifest Cache Bypass & Stale Invalidation
- **Conditional Cache Usage**: `tools/script_builder.py:build_channel_script` only loads a cached manifest when:
  1. `os.environ.get("SA_BOT_USE_CACHED_MANIFEST") == "1"`
  2. `manifest.get("dossier_sha1") == hashlib.sha1(dossier_file.read_bytes()).hexdigest()`
- **Stale Manifest Handling**: Cached manifests lacking `dossier_sha1` are rejected as stale with explicit diagnostic output.
- **Pre-execution Validation**: When cache is utilized, script validators (`check_repetition_and_4grams` and `verify_no_ungrounded_numbers`) execute prior to acceptance.

## 3. Test Verification
- `tests/test_investigative_engine.py`: 22/22 passed.
- `tests/test_producer_script_manifest.py`: 9/9 passed.
- `tests/test_full_production_pipeline.py`: 13/13 passed.
- Operational constraints maintained: zero LLM invocations, zero rendering tasks, zero scheduler modifications.

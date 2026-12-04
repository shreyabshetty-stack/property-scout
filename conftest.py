"""Root pytest config.

The app requires the LLM by default (LLM_REQUIRED=true): a turn the LLM cannot handle is
reported to the user instead of being answered with keyword rules. Test suites must also run
offline, so they opt back into the rule-based path unless the caller sets LLM_REQUIRED
explicitly. With a GROQ_API_KEY set, the LLM is still used first.
"""

import os

os.environ.setdefault("LLM_REQUIRED", "false")
# Offline, deterministic retrieval in tests: BM25 only unless RAG_EMBEDDINGS is set explicitly.
os.environ.setdefault("RAG_EMBEDDINGS", "off")

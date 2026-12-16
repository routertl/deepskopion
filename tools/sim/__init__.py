# rr unknown-llm (AI-generated)
"""tools/sim is a regular package, so `from sim import ...` resolves here when tools/ leads sys.path.

A directory without __init__.py is a namespace portion, and Python prefers a regular package named
`sim` anywhere on sys.path over it: an installed wheel that ships a top-level `sim` package would win
(DS-P2.416). Guarded by tools/tests/test_tools_regular_packages_ds_p2_416.py.
"""

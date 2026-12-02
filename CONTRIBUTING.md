# Contributing

For a calculation change, include the smallest public or fictional example that reproduces the behavior, the result you expected, and the quantity, clock and payout assumptions needed to check it by hand. Keep venue data and confidential trading records out of examples and issues.

From the repository root:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python tools/check_layout.py
```

The installed CLI and Python API both call the same audit functions. When changing a public field, update its format guide and exercise it through the normal entry point. Keep the default demos offline.

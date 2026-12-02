# Contributing

For a calculation change, include the smallest public or fictional example that reproduces the behavior, the result you expected, and the quantity, clock and payout assumptions needed to check it by hand. Keep venue data and confidential trading records out of examples and issues.

From the repository root:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python tools/check_layout.py
```

The installed CLI and Python API both call the same audit functions. When changing a public field, update its format guide and exercise it through the normal entry point. Keep the default demos offline.

Keep source-specific reproductions in `examples/`, beside their methods and provenance. The shared Python package owns the audit calculations. Use the [example index](examples/README.md) and the [guide index](docs/README.md) when adding a new case or input format. To check the OpenMarket result against its public inputs, follow the [reproduction instructions](examples/openmarket-btc/README.md).

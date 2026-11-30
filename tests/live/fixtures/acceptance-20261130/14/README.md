# tempconvert

A small Python library for converting temperatures between Celsius, Fahrenheit, and Kelvin.

## Installation

```bash
pip install tempconvert
```

Requires Python 3.8+.

## Usage

```python
from tempconvert import convert

convert(100, "C", "F")  # 212.0
convert(98.6, "F", "C")  # 37.0
convert(273.15, "K", "C")  # 0.0
```

### API

`convert(value, from_unit, to_unit) -> float`

- `value`: the temperature to convert.
- `from_unit`: `"C"`, `"F"`, or `"K"`.
- `to_unit`: `"C"`, `"F"`, or `"K"`.

Returns the converted temperature as a float.

### Error handling

Passing an unsupported unit raises `ValueError`.

```python
convert(20, "X", "C")
# ValueError: unsupported unit 'X'
```

## Running the tests

```bash
pytest
```

## License

MIT

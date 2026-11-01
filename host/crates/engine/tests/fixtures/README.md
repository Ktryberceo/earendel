# Test fixtures

`chatgpt-test-rsa.pk8`: a 2048-bit RSA private key (PKCS#8, DER) made for the tests on 2026-11-01
with `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -outform DER`. It signs the fake
OpenAI ID tokens in `tests/cloud.rs` and is trusted by nothing else. Not a secret.

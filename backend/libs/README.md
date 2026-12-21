# Local Java dependencies

The [complete SVLink website bundle](../../env/local_site.en.md) supplies the three required JARs. Verify its external checksum and internal manifest before copying them into a Git checkout. Place these files directly in this directory. The repository does not distribute the binaries. Check their SHA-256 digests before building; the parser verifies its pinned library at runtime.

- Maven: `ecc-alpha-5.1-web.jar`.
- Current annotation runtime and local website: `SDFA5.0.jar` and `ecc-alpha-5.1.jar`, in addition to the web JAR.
- The development defaults in application.yml also reference `SDFA.jar` and `annotate-ecc.jar`. For current behavior use the generated runtime and SDFA5.0.jar as described in the root README.

```text
a969d5db08299f89387cf5d8fb4846d59dbd0a6942331818cf112259d7d0f3ad  SDFA.jar
52203c444fdbe0399ebc37af8a6acd5c10d63d2a6fcee008b450b9f291907432  SDFA5.0.jar
2b46404799dac3f9b41a75da74aa12bc270f94e3e52770b587962809c1a8406c  annotate-ecc.jar
e7e9d820d06a6b246d2eba804ada67178bf9eebe934e775396f2f4ddc2f02d06  ecc-alpha-5.1-web.jar
6b0e21d506ecdcdcc81c97f6b9ff70a81ef14342299f7ebc4b1da11bddfdd6f2  ecc-alpha-5.1.jar
```

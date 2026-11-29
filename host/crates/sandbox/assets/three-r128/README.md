# Three.js r128

Pinned classic browser build and matching OrbitControls from https://registry.npmjs.org/three/-/three-0.128.0.tgz (upstream commit `d4aa9e00ea29808534a3e082f602c544e5f2419c`). The upstream MIT license is included in LICENSE.

Archive integrity: `sha512-i0ap/E+OaSfzw7bD1TtYnPo3VEplkl70WX5fZqZnfZsE3k3aSFudqrrC9ldFZfYFkn1zwDmBcdGfiIm/hnbyZA==`.

- `package/build/three.min.js` — SHA-256 `9274bbcec8d96168626c732b5d31c775aa8cfb7eaa0599bec0c175908a2c1ce2`
- `package/examples/js/controls/OrbitControls.js` — SHA-256 `02bb4ade710f3e607329e37a21f098bc3ac70eb6e33daf8a65e79f4db785e7b2`


## Offline delivery

HTML sources stay compact for editing. The browser check, artifact preview, Desktop copy and verified project ZIP embed supported scripts as data URLs, keeping their original bytes and script attributes. The MIT notice travels with the page. For an existing document, run `earendel-job-runner --export-html < source.html > standalone.html` to use the same packager without loading a model.

New pages use `vendor/three-r128/three.min.js` and `vendor/three-r128/OrbitControls.js`, relative to a page at the project's top. Before a delivery the host places these files (and LICENSE) in the project's `vendor/three-r128/` when a page uses them, and rewrites an older `earendel:three/r128/…` address to that relative path, so the delivered page works when its file is opened in any browser. The copies are not sources: the listing, the model and the size limits leave them out. The packager also recognizes the pinned 0.128.0 package paths on unpkg and jsDelivr and the cdnjs r128 Three.js build. Module scripts, other versions, other local scripts and mismatched integrity attributes keep their original references. CSP remains in force.

# Third-Party Design Sources

`assets/styles/37-result-review.css` adapts small grid-layout fragments from:

- AdminLTE: https://github.com/ColorlibHQ/AdminLTE/blob/master/src/scss/_app-wrapper.scss
  (source SHA `5ecc611dc9b1a8a4ef81981f9263f92ce857a384`).
- Tabler: https://github.com/tabler/tabler/blob/dev/core/scss/ui/_datagrid.scss
  (responsive metadata grid and zero-margin content).

The frameworks themselves are not bundled. The Gradio controls, application
logic, and scoped styles remain local to this project.

Visual reference only: https://www.mobanwang.com/mb/202402/21458.html
(data-report administration template). Its page restricts use to learning and
reference, so no code or assets from that template have been copied.
No uniform or verified download ranking is claimed for these sources.

## AdminLTE License

The MIT License (MIT)

Copyright (c) 2014-2023 ColorlibHQ

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Tabler License

The MIT License (MIT)

Copyright (c) 2018-2026 The Tabler Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.


## Vue frontend (2026-10-17)

The new `frontend/` layout preview uses Vue, Vue Router, Pinia, Reka UI and
Lucide Vue under their published licences. Exact versions and provenance are
recorded in `docs/项目计划/前端依赖与参考来源.md` and `frontend/package-lock.json`.
`frontend/public/third-party-notices.txt` preserves the runtime package licence
texts, including the Lucide ISC / Feather MIT notices. The build copies this
file to `dist/third-party-notices.txt`. Regenerate it with `npm run notices`.
The Vue Devtools API 6.6.4 npm package omits its licence file; the official
v6.6.4 text is retained in `frontend/licenses/vue-devtools-api-6.6.4-LICENSE`.
The layout uses original CSS informed by the Tabler 1.6.1 variable structure;
it does not bundle Tabler, Bootstrap, Vben or commercial template assets.


The review canvas prototype adds Konva 10.5.0 and vue-konva 4.0.1 (MIT).
Their full published licence texts are included in the generated runtime notices.
Exact registry integrity, source revisions and the reviewed node lifecycle are
recorded in `docs/项目计划/P2-复核画布实际原型.md` and the frontend lockfile.


## Optional host certificate tooling (2026-10-26)

The LAN operations draft references mkcert v1.4.4 (BSD 3-Clause), an external
Windows certificate issuance tool. It is not bundled or installed by this project.
Official source, release metadata, licence and the unverified binary boundary are
recorded in `docs/项目计划/P4-03证书运维与设备信任.md`. Future redistribution must
retain the upstream copyright and licence. Application TLS verification itself
uses Python standard-library SSL and does not require mkcert at runtime.

# Changelog

## [3.2.0](https://github.com/jgoedeke/IMCtermite/compare/v3.1.0...v3.2.0) (2026-12-17)


### Features

* **events:** stream samples from large numeric events ([#22](https://github.com/jgoedeke/IMCtermite/issues/22)) ([2444832](https://github.com/jgoedeke/IMCtermite/commit/24448320b84427b39110359011cabaf7dec5bc51))
* **imc3:** read shared numeric components in offline files ([#9](https://github.com/jgoedeke/IMCtermite/issues/9)) ([7c089c9](https://github.com/jgoedeke/IMCtermite/commit/7c089c92b9811af7da47a77ef006f7e1542f41e4))
* **metadata:** expose named IMC2 digital bits without splitting words ([#21](https://github.com/jgoedeke/IMCtermite/issues/21)) ([b83fb66](https://github.com/jgoedeke/IMCtermite/commit/b83fb66ee5119e8715d6877333adafb98bfeabf0))


### Bug Fixes

* avoid copying IMC2 channels during event streaming ([#11](https://github.com/jgoedeke/IMCtermite/issues/11)) ([cc3bea0](https://github.com/jgoedeke/IMCtermite/commit/cc3bea0d32d0e73f47f2595790e835f8172e541a))
* **events:** respect per-channel time base flags in IMC2 and IMC3 ([#18](https://github.com/jgoedeke/IMCtermite/issues/18)) ([cc7f4ee](https://github.com/jgoedeke/IMCtermite/commit/cc7f4eef8569a17d27219251438eb77c386eeacd))
* handle CX1 extensions and fractional IMC2 triggers ([#16](https://github.com/jgoedeke/IMCtermite/issues/16)) ([6e3e6e1](https://github.com/jgoedeke/IMCtermite/commit/6e3e6e12f167a9338791e47224e041e327424100))
* **imc2:** accept empty interleaved buffers and TSA end boundaries ([#8](https://github.com/jgoedeke/IMCtermite/issues/8)) ([5b0af45](https://github.com/jgoedeke/IMCtermite/commit/5b0af45da2b34bb5cc37cc70f308a0c14e9ee175))
* **imc2:** defer TSA event materialization until full load ([c7ff45d](https://github.com/jgoedeke/IMCtermite/commit/c7ff45d08a9addb0c6c07b8a604a41c4d3a32d98))
* **imc2:** preserve trailing zero-sample events ([#14](https://github.com/jgoedeke/IMCtermite/issues/14)) ([057e31b](https://github.com/jgoedeke/IMCtermite/commit/057e31b2bb92c2c336134308e2aed3137828ee42))
* **imc2:** skip entire parsed block before scanning ([#15](https://github.com/jgoedeke/IMCtermite/issues/15)) ([ec72e03](https://github.com/jgoedeke/IMCtermite/commit/ec72e039fe6bd2bb247078b2248fe93e68073f9d))
* **imc3:** skip offline envelopes and FAMOS variables ([#13](https://github.com/jgoedeke/IMCtermite/issues/13)) ([c21690d](https://github.com/jgoedeke/IMCtermite/commit/c21690ddc908ce7ac56f7f90909b96027fcedcb7))
* **metadata:** distinguish missing IMC2 triggers from event timestamps ([#10](https://github.com/jgoedeke/IMCtermite/issues/10)) ([716f510](https://github.com/jgoedeke/IMCtermite/commit/716f51048896e7150cb2acbf582bb441ad6cd644))
* **metadata:** retain explicit XY component units in IMC2 and IMC3 ([#19](https://github.com/jgoedeke/IMCtermite/issues/19)) ([aa8683d](https://github.com/jgoedeke/IMCtermite/commit/aa8683d2b3040e796b88babb356e39cf8471fdcc))
* **tsa:** keep complete events at physical recording boundaries ([#20](https://github.com/jgoedeke/IMCtermite/issues/20)) ([6d7dd32](https://github.com/jgoedeke/IMCtermite/commit/6d7dd325d95fc0887273166f07012d9745c9d801))

## [3.1.0](https://github.com/jgoedeke/IMCtermite/compare/v3.0.0...v3.1.0) (2026-11-20)


### Features

* **packaging:** add Python 3.14 wheel builds and CI coverage ([872cfbd](https://github.com/jgoedeke/IMCtermite/commit/872cfbd186471d76a911f9f579393cc1e93480db))


### Performance Improvements

* **parser:** add compact numeric x-axis bounds ([6df6964](https://github.com/jgoedeke/IMCtermite/commit/6df696478d6465fc38df53fa72b705cffe045446))

## [3.0.0](https://github.com/jgoedeke/IMCtermite/compare/v3.0.0-rc2...v3.0.0) (2026-09-30)


### Features

* add native payload, TSA segments, and metadata APIs ([c4b1f21](https://github.com/jgoedeke/IMCtermite/commit/c4b1f21ad24b3ccd9eece8feaa7b408d0dcf2f0e))
* add typed metadata classes and corresponding python APIs for file, group, and text object metadata ([7fda47f](https://github.com/jgoedeke/IMCtermite/commit/7fda47f5d0929858f8d319a65dd77ac8d5d606e2))
* Implement typed channel metadata API and update documentation ([b35d9e2](https://github.com/jgoedeke/IMCtermite/commit/b35d9e2800d7b220e908172cbc59ba31364898e4))
* **release:** automate imctermite3 publishing with OIDC ([1d53fab](https://github.com/jgoedeke/IMCtermite/commit/1d53fab3c19d65277ed50b79cf6430af8e000ef8))


### Bug Fixes

* **parser:** support shared packed IMC2 component buffers ([9e8b044](https://github.com/jgoedeke/IMCtermite/commit/9e8b044895e519ab9dd07e9bd469c098fb2cc35f))

# Results

Written by `bench/report.py` from the `.jsonl` files next to it.

| Commits | Number | Added lines judged | Can go | 95% interval | Median commit |
| --- | --- | --- | --- | --- | --- |
| Signed by an agent | 38 | 994 | 22.3% | 13% to 33% | 8% |
| Not signed | 58 | 1988 | 15.4% | 11% to 20% | 10% |
| Signed by an agent, without performance work | 32 | 884 | 18.2% | 9% to 28% | 7% |
| Not signed, without performance work | 55 | 1531 | 14.6% | 9% to 20% | 7% |
| Without commits where a test failed before | 79 | 2418 | 20.2% | 16% to 25% | 10% |
| Projects some rules were written on | 58 | 1752 | 17.3% | 11% to 24% | 6% |
| New projects | 38 | 1230 | 18.3% | 12% to 25% | 12% |

Commits where a test failed with the lines gone: 0 of 96.
Median time: 34s, 38 test runs. Longest: 15 min.
Commits left out: 2 (zavorra).

| Effect | Findings | Lines | With a call in which they matter |
| --- | --- | --- | --- |
| unchecked | 73 | 164 | 0 |
| unknown | 83 | 132 | 4 |
| never runs | 43 | 117 | 14 |
| nothing | 35 | 57 | 9 |
| unused | 3 | 34 | 0 |
| work | 10 | 24 | 10 |

## With half of the tests hidden

96 commits, 428 findings. Zavorra had half of the tests. Did the others need the lines?

| What Zavorra said | Findings | A hidden test runs them | Needed | Needed, by lines |
| --- | --- | --- | --- | --- |
| Anything | 428 | 400 | 37% | 42% |
| Effect: unused | 14 | 14 | 14% | 20% |
| Effect: nothing | 54 | 47 | 26% | 24% |
| Effect: work | 14 | 13 | 15% | 7% |
| Effect: unchecked | 79 | 74 | 19% | 26% |
| Effect: never runs | 162 | 152 | 66% | 67% |
| Effect: unknown | 105 | 100 | 17% | 23% |
| A call in which it matters: yes | 54 | 52 | 63% | 63% |
| A call in which it matters: none in 20 calls or more | 77 | 74 | 35% | 41% |
| A call in which it matters: not looked for, or in few | 283 | 260 | 33% | 41% |

## Every commit

| Project | Commit | Signed | Judged | Can go | Tests | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| boltons | [99dec84c99](https://github.com/mahmoud/boltons/commit/99dec84c99d02d8259093c0d520769b28d4d2aaf) | yes | 33 | 16 | 447 | 17 |
| boltons | [3fe7b949a2](https://github.com/mahmoud/boltons/commit/3fe7b949a2307002c3e4dbecb858372f77f6bb78) | no | 66 | 26 | 527 | 35 |
| boltons | [40fffc5ba0](https://github.com/mahmoud/boltons/commit/40fffc5ba0a84315c79813daa47db35157d64556) | no | 19 | 7 | 539 | 15 |
| boltons | [42586df3dd](https://github.com/mahmoud/boltons/commit/42586df3dd672c11f5376b8d9a42e26c05cf5543) | no | 11 | 0 | 431 | 17 |
| boltons | [b5c495bec2](https://github.com/mahmoud/boltons/commit/b5c495bec206741ec25cd82ecc869e0b59bb0d10) | no | 11 | 1 | 468 | 20 |
| build | [1904c7768d](https://github.com/pypa/build/commit/1904c7768d7591f40e5bf95014f9c383fc9d524d) | yes | 12 | 1 | 213 | 326 |
| build | [820d4e5638](https://github.com/pypa/build/commit/820d4e5638eda9aa744528ab6b9a0e4be98d7d41) | yes | 10 | 4 | 269 | 282 |
| build | [48a62585c2](https://github.com/pypa/build/commit/48a62585c2ff3c81281fa82d7ba52f57e422e6a4) | no | 14 | 0 | 212 | 40 |
| build | [9ac8718f5f](https://github.com/pypa/build/commit/9ac8718f5ffaeba3660b02158822047c580b194e) | no | 32 | 4 | 226 | 666 |
| build | [f4ebd495cc](https://github.com/pypa/build/commit/f4ebd495cc0c2c74155bd4fe48b76399fb7927ac) | no | 84 | 2 | 212 | 311 |
| build | [f9e81b309b](https://github.com/pypa/build/commit/f9e81b309bd1d64ba73dcb2be27ec7151b2e8ca7) | no | 17 | 1 | 221 | 190 |
| cachetools | [01eba78f12](https://github.com/tkem/cachetools/commit/01eba78f12fd6d1ca598ae8de60405f0e28bc305) | yes | 73 | 0 | 462 | 20 |
| cachetools | [81d80e52d7](https://github.com/tkem/cachetools/commit/81d80e52d701a9a9b1129b7d01e3ce5fe69d07f6) | yes | 18 | 3 | 408 | 6 |
| cachetools | [ec33a65aba](https://github.com/tkem/cachetools/commit/ec33a65abac52f1e04a3946274b3ccbfcd819f0b) | yes | 18 | 0 | 498 | 6 |
| cachetools | [2aeffb0448](https://github.com/tkem/cachetools/commit/2aeffb0448b06151c60b239f95a139d58dc458fd) | no | 46 | 24 | 213 | 50 |
| cachetools | [a14178f0cd](https://github.com/tkem/cachetools/commit/a14178f0cd3d03db5604e1518e0954cf4bd04645) | no | 11 | 11 | 416 | 6 |
| cachetools | [b34643f371](https://github.com/tkem/cachetools/commit/b34643f37174751df37016899f4e7f5f6b189012) | no | 18 | 2 | 368 | 7 |
| cachetools | [d0efb77325](https://github.com/tkem/cachetools/commit/d0efb773252f2f94d450bc7747e3fc3faaa42f9a) | no | 35 | 0 | 388 | 12 |
| isort | [074f7fe851](https://github.com/PyCQA/isort/commit/074f7fe8519bbbd14e72a83576f1e8f9d86036de) | yes | 12 | 1 | 922 | 64 |
| isort | [07d327519e](https://github.com/PyCQA/isort/commit/07d327519ec3d3fa54659ba52c3c0eda072c0d05) | yes | 114 | 3 | 568 | 248 |
| isort | [8b2a736db1](https://github.com/PyCQA/isort/commit/8b2a736db1babddbee58509ac54323cf2e91aa14) | yes | 12 | 4 | 630 | 33 |
| isort | [34e6614d27](https://github.com/PyCQA/isort/commit/34e6614d2727ad6bc3bee470f9195bcf49f77fb9) | no | 33 | 0 | 701 | 15 |
| isort | [5741a9b395](https://github.com/PyCQA/isort/commit/5741a9b3959fa0af8d1757549b5b08cc2549a3cf) | no | 19 | 3 | 746 | 130 |
| isort | [5b4633e874](https://github.com/PyCQA/isort/commit/5b4633e874f42e1c35e96eedab4147b9f996d7d7) | no | 10 | 1 | 849 | 48 |
| isort | [91476cf10d](https://github.com/PyCQA/isort/commit/91476cf10dff4c963c3efb2c92af4910fa9fd48b) | no | 19 | 0 | 670 | 26 |
| isort | [a1ef8152f8](https://github.com/PyCQA/isort/commit/a1ef8152f855e6dee3422f8b238cd74650f4a69a) | no | 18 | 0 | 920 | 12 |
| isort | [c652e7ea62](https://github.com/PyCQA/isort/commit/c652e7ea6248f9b767387b4d5d153fdd47eeddab) | no | 10 | 0 | 885 | 38 |
| marshmallow | [256f0aabbc](https://github.com/marshmallow-code/marshmallow/commit/256f0aabbc18232219e33854999372cfe1643f52) | no | 24 | 0 | 1176 | 11 |
| marshmallow | [c1e727e16b](https://github.com/marshmallow-code/marshmallow/commit/c1e727e16bed9851c6e77dde0119ee2d4f1ba08d) | no | 10 | 0 | 1157 | 2 |
| mistune | [2b04d7ba34](https://github.com/lepture/mistune/commit/2b04d7ba341c16ac78fe82d3076bdd5c3de87c69) | no | 14 | 0 | 1070 | 6 |
| mistune | [4a382986bf](https://github.com/lepture/mistune/commit/4a382986bf6ea948d2bed9ac433d493019f3299e) | no | 16 | 6 | 1178 | 12 |
| mistune | [56cd21e5b9](https://github.com/lepture/mistune/commit/56cd21e5b9ca3c18e48c3ae2281538ad51bd382c) | no | 286 | 50 | 1324 | 464 |
| mistune | [bf95c32917](https://github.com/lepture/mistune/commit/bf95c3291731d4c014461b60650e582f3bddd8c9) | no | 18 | 9 | 1046 | 55 |
| more-itertools | [18c57c720f](https://github.com/more-itertools/more-itertools/commit/18c57c720fc5a7672439ea45a5393a8c1ff40d1e) | no | 58 | 0 | 714 | 24 |
| more-itertools | [21d3d88359](https://github.com/more-itertools/more-itertools/commit/21d3d88359437146a6d8882328df4bd73edd685c) | no | 20 | 0 | 694 | 10 |
| more-itertools | [6887a7bd5a](https://github.com/more-itertools/more-itertools/commit/6887a7bd5ac3787a8721eddca9c93dd4d3eda5f7) | no | 24 | 6 | 681 | 114 |
| more-itertools | [dc2664b4a7](https://github.com/more-itertools/more-itertools/commit/dc2664b4a7c66209485c9f5e359137bf4b365eb3) | no | 14 | 1 | 739 | 45 |
| packaging | [154b7c8759](https://github.com/pypa/packaging/commit/154b7c8759cf9e601a43a5fbea09406fae4a19e0) | yes | 20 | 19 | 63808 | 141 |
| packaging | [20d631af92](https://github.com/pypa/packaging/commit/20d631af92bc027d4727b893f9e32d1c0fda0a6c) | yes | 21 | 0 | 63703 | 47 |
| packaging | [48a8a06980](https://github.com/pypa/packaging/commit/48a8a069805291186522de3eff73ea80a8ca96ad) | yes | 61 | 26 | 61513 | 156 |
| packaging | [72f951fde6](https://github.com/pypa/packaging/commit/72f951fde68ca849f2ad5f2db819ba26fae7d76d) | yes | 10 | 6 | 63814 | 161 |
| packaging | [823b44ed1f](https://github.com/pypa/packaging/commit/823b44ed1f904084a77ae3adf0ef130af6365f84) | yes | 20 | 0 | 61488 | 73 |
| packaging | [b32ed54d81](https://github.com/pypa/packaging/commit/b32ed54d81d3986dc440d855d382e01d95309603) | yes | 31 | 29 | 63738 | 171 |
| packaging | [08c75d0881](https://github.com/pypa/packaging/commit/08c75d0881f9190add04c162b930c27b0fd759a3) | no | 59 | 0 | 64244 | 50 |
| packaging | [23669b1b69](https://github.com/pypa/packaging/commit/23669b1b69fb5fffbc773a68fc099166fc847356) | no | 22 | 0 | 62438 | 34 |
| packaging | [b2986d4bd3](https://github.com/pypa/packaging/commit/b2986d4bd34093aa9c85efb0e94143d8de8db743) | no | 45 | 0 | 27576 | 23 |
| packaging | [c411a96fea](https://github.com/pypa/packaging/commit/c411a96fea8dd0091db7044c52d26bfb2e70cfa8) | no | 49 | 11 | 62096 | 172 |
| packaging | [efc0071b27](https://github.com/pypa/packaging/commit/efc0071b27d206d1b41f5a490ddaa60ea1c4001f) | no | 153 | 24 | 64207 | 384 |
| packaging | [f0f726d264](https://github.com/pypa/packaging/commit/f0f726d2649299e86e836d9331bc1c03d88df10d) | no | 13 | 9 | 27298 | 78 |
| pluggy | [1b23f2e17e](https://github.com/pytest-dev/pluggy/commit/1b23f2e17e84177909a20145c8811cc31b779634) | yes | 29 | 5 | 193 | 5 |
| pluggy | [aa6e1f43a2](https://github.com/pytest-dev/pluggy/commit/aa6e1f43a240b4aea292c576994d214d5aa1d4ff) | yes | 24 | 6 | 166 | 33 |
| pluggy | [ccae6b9e72](https://github.com/pytest-dev/pluggy/commit/ccae6b9e72dc24a3dab37174d67a28f3396536f3) | yes | 11 | 0 | 204 | 3 |
| pluggy | [d5220f7b75](https://github.com/pytest-dev/pluggy/commit/d5220f7b75a06f7fffedd9cad431ebf9407701a6) | yes | 29 | 3 | 201 | 5 |
| pluggy | [51ec4486b9](https://github.com/pytest-dev/pluggy/commit/51ec4486b9d47da944725b0326a412cf9b7518bf) | no | 16 | 3 | 183 | 14 |
| pluggy | [b2d1c4c5ea](https://github.com/pytest-dev/pluggy/commit/b2d1c4c5ea423ac629fefa9c45ffe052f7b8d08e) | no | 12 | 8 | 146 | 10 |
| pydantic-extra-types | [a52b332378](https://github.com/pydantic/pydantic-extra-types/commit/a52b332378548f08907f25d2f14dfd7790e2d3a7) | no | 53 | 17 | 13814 | 49 |
| pydantic-extra-types | [ab03254d90](https://github.com/pydantic/pydantic-extra-types/commit/ab03254d904a576b7e2c941e53d677703a1883e6) | no | 18 | 3 | 13314 | 26 |
| pydantic-extra-types | [b59def561b](https://github.com/pydantic/pydantic-extra-types/commit/b59def561b65a5200d61253d868fbab34877c136) | no | 15 | 6 | 13840 | 32 |
| pydantic-extra-types | [c0e2eaa272](https://github.com/pydantic/pydantic-extra-types/commit/c0e2eaa272212d4f6e5c0026e2946f205ec31b14) | no | 11 | 0 | 13878 | 9 |
| pydantic-settings | [1810a88305](https://github.com/pydantic/pydantic-settings/commit/1810a883051dc4863678b012285e73aaecba21c9) | yes | 10 | 0 | 662 | 10 |
| pydantic-settings | [1d0ea26f9e](https://github.com/pydantic/pydantic-settings/commit/1d0ea26f9e04ec9e20767d70e4508bb33c8708e7) | yes | 13 | 5 | 687 | 66 |
| pydantic-settings | [533010f050](https://github.com/pydantic/pydantic-settings/commit/533010f0509559a6d4bc44ea72f721e69e23f77b) | yes | 20 | 0 | 1704 | 30 |
| pydantic-settings | [d12539fcdb](https://github.com/pydantic/pydantic-settings/commit/d12539fcdbcb441453264ea80ec6f0ecf2b076d6) | yes | 12 | 0 | 1559 | 19 |
| pydantic-settings | [d26fc0c394](https://github.com/pydantic/pydantic-settings/commit/d26fc0c3944fe68cf169f86386988bb83e3df2d8) | yes | 48 | 1 | 720 | 70 |
| pydantic-settings | [ed7fefd03a](https://github.com/pydantic/pydantic-settings/commit/ed7fefd03abdb19b846e22a2b363727d57b5a7f6) | yes | 14 | 0 | 1695 | 22 |
| pydantic-settings | [159ef14dc1](https://github.com/pydantic/pydantic-settings/commit/159ef14dc1d299a29992283060d038cf6e6d3b56) | no | 10 | 4 | 425 | 27 |
| pydantic-settings | [21c7093837](https://github.com/pydantic/pydantic-settings/commit/21c709383721610992bcd34de04386b7d911089b) | no | 75 | 25 | 534 | 67 |
| pydantic-settings | [4a6ffcaeae](https://github.com/pydantic/pydantic-settings/commit/4a6ffcaeae451199b1873c6709b28aceae7317a7) | no | 137 | 5 | 486 | 32 |
| pydantic-settings | [7d4273edee](https://github.com/pydantic/pydantic-settings/commit/7d4273edee47e1a37705c691e87cecfdf7659b42) | no | 12 | 6 | 526 | 77 |
| pydantic-settings | [bb6536be12](https://github.com/pydantic/pydantic-settings/commit/bb6536be12e5bd176267f2220547ffbd0cd1fa40) | no | 20 | 1 | 594 | 58 |
| pydantic-settings | [be11824109](https://github.com/pydantic/pydantic-settings/commit/be118241093aedf4029254b19ad3dedd41fd43f5) | no | 72 | 9 | 438 | 62 |
| sqlglot | [54e1455fd7](https://github.com/tobymao/sqlglot/commit/54e1455fd7566b2f0b8450a49b5c274b6161d625) | yes | 14 | 7 | 1324 | 919 |
| sqlglot | [93aa16deb9](https://github.com/tobymao/sqlglot/commit/93aa16deb98a0f85b4613405e2cfd2a5685bc3fb) | yes | 12 | 0 | 1324 | 98 |
| sqlglot | [f8c314c449](https://github.com/tobymao/sqlglot/commit/f8c314c449080860604b9ddd716d6bc75c89155f) | yes | 21 | 0 | 1372 | 85 |
| sqlglot | [95b8fb643c](https://github.com/tobymao/sqlglot/commit/95b8fb643cea1569ee7a6ef9f6fd790c0d6621fe) | no | 15 | 0 | 983 | 74 |
| sqlglot | [b930f0dc17](https://github.com/tobymao/sqlglot/commit/b930f0dc17dac811159a243bdf61d48c01bb8fae) | no | 15 | 0 | 1731 | 109 |
| sqlglot | [e18a24e108](https://github.com/tobymao/sqlglot/commit/e18a24e108976910e55b77d863fa4b5eeb622684) | no | 26 | 4 | 1049 | 173 |
| sqlite-utils | [0bad21280f](https://github.com/simonw/sqlite-utils/commit/0bad21280fc29e42a58358a68f702cd270bb9094) | yes | 26 | 2 | 1106 | 89 |
| sqlite-utils | [29ca9d27e2](https://github.com/simonw/sqlite-utils/commit/29ca9d27e24be818a26fff41450664ef771a03a0) | yes | 13 | 5 | 1282 | 119 |
| sqlite-utils | [3309bd443a](https://github.com/simonw/sqlite-utils/commit/3309bd443a45d28f6c11caea67d6323e02a8879a) | yes | 11 | 1 | 1771 | 85 |
| sqlite-utils | [77d241959c](https://github.com/simonw/sqlite-utils/commit/77d241959c90d34f3b2122c57a5f134ead61f9f0) | yes | 108 | 37 | 1228 | 306 |
| sqlite-utils | [862944bc38](https://github.com/simonw/sqlite-utils/commit/862944bc38381ea4cb23fe050e0481c4a7495447) | yes | 11 | 0 | 1087 | 20 |
| sqlite-utils | [b75edf4b30](https://github.com/simonw/sqlite-utils/commit/b75edf4b30dd500747f6f9f5f1dcb52c03a5b442) | yes | 37 | 13 | 1173 | 134 |
| sqlite-utils | [57192ef4e3](https://github.com/simonw/sqlite-utils/commit/57192ef4e36c334bc2946a10547bf64d63621127) | no | 52 | 9 | 1455 | 164 |
| sqlite-utils | [6225eba5c8](https://github.com/simonw/sqlite-utils/commit/6225eba5c8daf97a5e459e9fcce2e46bcd022f50) | no | 17 | 0 | 1245 | 24 |
| sqlite-utils | [af0d6a0c1f](https://github.com/simonw/sqlite-utils/commit/af0d6a0c1fdd04cba37e60432bb1b93800fedc9a) | no | 39 | 0 | 1541 | 32 |
| sqlite-utils | [f0fb6ebae3](https://github.com/simonw/sqlite-utils/commit/f0fb6ebae3cb9eb1ac4789ab0a2534383c56c3e9) | no | 10 | 2 | 1637 | 80 |
| sqlite-utils | [f726ea4a65](https://github.com/simonw/sqlite-utils/commit/f726ea4a65c3ce9eaff67057908ee8f2fe7f81e0) | no | 11 | 0 | 1385 | 23 |
| sqlite-utils | [f8ad92f9cb](https://github.com/simonw/sqlite-utils/commit/f8ad92f9cb7e7a2d02ce1ff29d3cfa544d41f9cf) | no | 15 | 0 | 1880 | 30 |
| tenacity | [1106b9a168](https://github.com/jd/tenacity/commit/1106b9a168c561a5a8b50d97ba6a997ad4483d39) | yes | 12 | 0 | 158 | 9 |
| tenacity | [44eaefbbd0](https://github.com/jd/tenacity/commit/44eaefbbd0ec89fca573a1fffd55d149ac29cca9) | yes | 28 | 24 | 147 | 12 |
| tenacity | [70083b802c](https://github.com/jd/tenacity/commit/70083b802cd37f15ad5a7bece152fc2d8e7ed4ec) | yes | 10 | 0 | 136 | 7 |
| tenacity | [cb320c4d80](https://github.com/jd/tenacity/commit/cb320c4d80d8af7e8953dbf40224172a06b9b977) | yes | 16 | 1 | 151 | 32 |
| tenacity | [29d398bd21](https://github.com/jd/tenacity/commit/29d398bd21af492abeecd9fc9d33c48dc4d5fc08) | no | 11 | 0 | 169 | 6 |
| tenacity | [815c34fec2](https://github.com/jd/tenacity/commit/815c34fec2c8d64fe2bc8a6bdd79bfb41f1938c6) | no | 10 | 2 | 125 | 14 |
| tenacity | [868c60b80c](https://github.com/jd/tenacity/commit/868c60b80cd84273bf15a8b3f5c2026776728e5f) | no | 18 | 4 | 165 | 22 |

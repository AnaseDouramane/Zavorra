# Results

Written by `bench/report.py` from the `.jsonl` files next to it.

| Commits | Number | Added lines judged | Can go | 95% interval | Median commit |
| --- | --- | --- | --- | --- | --- |
| Signed by an agent | 28 | 742 | 25.9% | 14% to 39% | 8% |
| Not signed | 30 | 1015 | 10.7% | 6% to 15% | 2% |
| Signed by an agent, without performance work | 24 | 660 | 20.6% | 10% to 32% | 7% |
| Not signed, without performance work | 29 | 862 | 9.9% | 5% to 15% | 0% |

Commits where a test failed with the lines gone: 0 of 58.
Median time: 65s, 20 test runs.
Commits left out: 1 (zavorra).

| Why | Lines |
| --- | --- |
| tests run it, none fails without it | 159 |
| no test runs it | 65 |
| tests pass without the condition | 37 |
| no test fails without it | 35 |
| no test makes it catch anything | 5 |

| Project | Commit | Signed | Judged | Can go | Tests | Seconds |
| --- | --- | --- | --- | --- | --- | --- |
| isort | [074f7fe851](https://github.com/PyCQA/isort/commit/074f7fe8519bbbd14e72a83576f1e8f9d86036de) | yes | 12 | 1 | 922 | 28 |
| isort | [07d327519e](https://github.com/PyCQA/isort/commit/07d327519ec3d3fa54659ba52c3c0eda072c0d05) | yes | 114 | 3 | 568 | 184 |
| isort | [8b2a736db1](https://github.com/PyCQA/isort/commit/8b2a736db1babddbee58509ac54323cf2e91aa14) | yes | 12 | 4 | 630 | 33 |
| isort | [34e6614d27](https://github.com/PyCQA/isort/commit/34e6614d2727ad6bc3bee470f9195bcf49f77fb9) | no | 33 | 0 | 701 | 52 |
| isort | [5741a9b395](https://github.com/PyCQA/isort/commit/5741a9b3959fa0af8d1757549b5b08cc2549a3cf) | no | 19 | 3 | 746 | 72 |
| isort | [5b4633e874](https://github.com/PyCQA/isort/commit/5b4633e874f42e1c35e96eedab4147b9f996d7d7) | no | 10 | 1 | 849 | 34 |
| isort | [91476cf10d](https://github.com/PyCQA/isort/commit/91476cf10dff4c963c3efb2c92af4910fa9fd48b) | no | 19 | 0 | 670 | 15 |
| isort | [a1ef8152f8](https://github.com/PyCQA/isort/commit/a1ef8152f855e6dee3422f8b238cd74650f4a69a) | no | 18 | 0 | 920 | 32 |
| isort | [c652e7ea62](https://github.com/PyCQA/isort/commit/c652e7ea6248f9b767387b4d5d153fdd47eeddab) | no | 10 | 0 | 885 | 24 |
| packaging | [154b7c8759](https://github.com/pypa/packaging/commit/154b7c8759cf9e601a43a5fbea09406fae4a19e0) | yes | 20 | 19 | 63808 | 104 |
| packaging | [20d631af92](https://github.com/pypa/packaging/commit/20d631af92bc027d4727b893f9e32d1c0fda0a6c) | yes | 21 | 0 | 63703 | 85 |
| packaging | [48a8a06980](https://github.com/pypa/packaging/commit/48a8a069805291186522de3eff73ea80a8ca96ad) | yes | 61 | 26 | 61513 | 215 |
| packaging | [72f951fde6](https://github.com/pypa/packaging/commit/72f951fde68ca849f2ad5f2db819ba26fae7d76d) | yes | 10 | 6 | 63814 | 105 |
| packaging | [823b44ed1f](https://github.com/pypa/packaging/commit/823b44ed1f904084a77ae3adf0ef130af6365f84) | yes | 20 | 0 | 61488 | 70 |
| packaging | [b32ed54d81](https://github.com/pypa/packaging/commit/b32ed54d81d3986dc440d855d382e01d95309603) | yes | 31 | 31 | 63738 | 83 |
| packaging | [08c75d0881](https://github.com/pypa/packaging/commit/08c75d0881f9190add04c162b930c27b0fd759a3) | no | 59 | 0 | 64244 | 64 |
| packaging | [23669b1b69](https://github.com/pypa/packaging/commit/23669b1b69fb5fffbc773a68fc099166fc847356) | no | 22 | 0 | 62438 | 42 |
| packaging | [b2986d4bd3](https://github.com/pypa/packaging/commit/b2986d4bd34093aa9c85efb0e94143d8de8db743) | no | 45 | 0 | 27576 | 48 |
| packaging | [c411a96fea](https://github.com/pypa/packaging/commit/c411a96fea8dd0091db7044c52d26bfb2e70cfa8) | no | 49 | 11 | 62096 | 174 |
| packaging | [efc0071b27](https://github.com/pypa/packaging/commit/efc0071b27d206d1b41f5a490ddaa60ea1c4001f) | no | 153 | 24 | 64207 | 563 |
| packaging | [f0f726d264](https://github.com/pypa/packaging/commit/f0f726d2649299e86e836d9331bc1c03d88df10d) | no | 13 | 9 | 27298 | 51 |
| pydantic-settings | [1810a88305](https://github.com/pydantic/pydantic-settings/commit/1810a883051dc4863678b012285e73aaecba21c9) | yes | 10 | 0 | 662 | 37 |
| pydantic-settings | [1d0ea26f9e](https://github.com/pydantic/pydantic-settings/commit/1d0ea26f9e04ec9e20767d70e4508bb33c8708e7) | yes | 13 | 5 | 687 | 78 |
| pydantic-settings | [533010f050](https://github.com/pydantic/pydantic-settings/commit/533010f0509559a6d4bc44ea72f721e69e23f77b) | yes | 20 | 0 | 1704 | 79 |
| pydantic-settings | [d12539fcdb](https://github.com/pydantic/pydantic-settings/commit/d12539fcdbcb441453264ea80ec6f0ecf2b076d6) | yes | 12 | 0 | 1559 | 23 |
| pydantic-settings | [d26fc0c394](https://github.com/pydantic/pydantic-settings/commit/d26fc0c3944fe68cf169f86386988bb83e3df2d8) | yes | 53 | 6 | 720 | 94 |
| pydantic-settings | [ed7fefd03a](https://github.com/pydantic/pydantic-settings/commit/ed7fefd03abdb19b846e22a2b363727d57b5a7f6) | yes | 14 | 0 | 1695 | 36 |
| pydantic-settings | [159ef14dc1](https://github.com/pydantic/pydantic-settings/commit/159ef14dc1d299a29992283060d038cf6e6d3b56) | no | 10 | 3 | 425 | 23 |
| pydantic-settings | [21c7093837](https://github.com/pydantic/pydantic-settings/commit/21c709383721610992bcd34de04386b7d911089b) | no | 75 | 21 | 534 | 130 |
| pydantic-settings | [4a6ffcaeae](https://github.com/pydantic/pydantic-settings/commit/4a6ffcaeae451199b1873c6709b28aceae7317a7) | no | 137 | 5 | 486 | 145 |
| pydantic-settings | [7d4273edee](https://github.com/pydantic/pydantic-settings/commit/7d4273edee47e1a37705c691e87cecfdf7659b42) | no | 12 | 6 | 526 | 54 |
| pydantic-settings | [bb6536be12](https://github.com/pydantic/pydantic-settings/commit/bb6536be12e5bd176267f2220547ffbd0cd1fa40) | no | 20 | 1 | 594 | 65 |
| pydantic-settings | [be11824109](https://github.com/pydantic/pydantic-settings/commit/be118241093aedf4029254b19ad3dedd41fd43f5) | no | 72 | 9 | 438 | 88 |
| sqlglot | [54e1455fd7](https://github.com/tobymao/sqlglot/commit/54e1455fd7566b2f0b8450a49b5c274b6161d625) | yes | 14 | 7 | 1324 | 530 |
| sqlglot | [93aa16deb9](https://github.com/tobymao/sqlglot/commit/93aa16deb98a0f85b4613405e2cfd2a5685bc3fb) | yes | 12 | 0 | 1324 | 180 |
| sqlglot | [f8c314c449](https://github.com/tobymao/sqlglot/commit/f8c314c449080860604b9ddd716d6bc75c89155f) | yes | 21 | 0 | 1372 | 153 |
| sqlglot | [95b8fb643c](https://github.com/tobymao/sqlglot/commit/95b8fb643cea1569ee7a6ef9f6fd790c0d6621fe) | no | 15 | 0 | 983 | 147 |
| sqlglot | [b930f0dc17](https://github.com/tobymao/sqlglot/commit/b930f0dc17dac811159a243bdf61d48c01bb8fae) | no | 15 | 0 | 1731 | 175 |
| sqlglot | [e18a24e108](https://github.com/tobymao/sqlglot/commit/e18a24e108976910e55b77d863fa4b5eeb622684) | no | 26 | 0 | 1049 | 338 |
| sqlite-utils | [0bad21280f](https://github.com/simonw/sqlite-utils/commit/0bad21280fc29e42a58358a68f702cd270bb9094) | yes | 26 | 2 | 1106 | 80 |
| sqlite-utils | [29ca9d27e2](https://github.com/simonw/sqlite-utils/commit/29ca9d27e24be818a26fff41450664ef771a03a0) | yes | 13 | 5 | 1282 | 52 |
| sqlite-utils | [3309bd443a](https://github.com/simonw/sqlite-utils/commit/3309bd443a45d28f6c11caea67d6323e02a8879a) | yes | 11 | 1 | 1771 | 62 |
| sqlite-utils | [77d241959c](https://github.com/simonw/sqlite-utils/commit/77d241959c90d34f3b2122c57a5f134ead61f9f0) | yes | 108 | 38 | 1228 | 251 |
| sqlite-utils | [862944bc38](https://github.com/simonw/sqlite-utils/commit/862944bc38381ea4cb23fe050e0481c4a7495447) | yes | 11 | 0 | 1087 | 21 |
| sqlite-utils | [b75edf4b30](https://github.com/simonw/sqlite-utils/commit/b75edf4b30dd500747f6f9f5f1dcb52c03a5b442) | yes | 37 | 13 | 1173 | 60 |
| sqlite-utils | [57192ef4e3](https://github.com/simonw/sqlite-utils/commit/57192ef4e36c334bc2946a10547bf64d63621127) | no | 52 | 9 | 1455 | 121 |
| sqlite-utils | [6225eba5c8](https://github.com/simonw/sqlite-utils/commit/6225eba5c8daf97a5e459e9fcce2e46bcd022f50) | no | 17 | 0 | 1245 | 31 |
| sqlite-utils | [af0d6a0c1f](https://github.com/simonw/sqlite-utils/commit/af0d6a0c1fdd04cba37e60432bb1b93800fedc9a) | no | 39 | 0 | 1541 | 66 |
| sqlite-utils | [f0fb6ebae3](https://github.com/simonw/sqlite-utils/commit/f0fb6ebae3cb9eb1ac4789ab0a2534383c56c3e9) | no | 10 | 2 | 1637 | 58 |
| sqlite-utils | [f726ea4a65](https://github.com/simonw/sqlite-utils/commit/f726ea4a65c3ce9eaff67057908ee8f2fe7f81e0) | no | 11 | 0 | 1385 | 24 |
| sqlite-utils | [f8ad92f9cb](https://github.com/simonw/sqlite-utils/commit/f8ad92f9cb7e7a2d02ce1ff29d3cfa544d41f9cf) | no | 15 | 0 | 1880 | 254 |
| tenacity | [1106b9a168](https://github.com/jd/tenacity/commit/1106b9a168c561a5a8b50d97ba6a997ad4483d39) | yes | 12 | 0 | 158 | 14 |
| tenacity | [44eaefbbd0](https://github.com/jd/tenacity/commit/44eaefbbd0ec89fca573a1fffd55d149ac29cca9) | yes | 28 | 24 | 147 | 9 |
| tenacity | [70083b802c](https://github.com/jd/tenacity/commit/70083b802cd37f15ad5a7bece152fc2d8e7ed4ec) | yes | 10 | 0 | 136 | 12 |
| tenacity | [cb320c4d80](https://github.com/jd/tenacity/commit/cb320c4d80d8af7e8953dbf40224172a06b9b977) | yes | 16 | 1 | 151 | 28 |
| tenacity | [29d398bd21](https://github.com/jd/tenacity/commit/29d398bd21af492abeecd9fc9d33c48dc4d5fc08) | no | 11 | 0 | 169 | 12 |
| tenacity | [815c34fec2](https://github.com/jd/tenacity/commit/815c34fec2c8d64fe2bc8a6bdd79bfb41f1938c6) | no | 10 | 2 | 125 | 11 |
| tenacity | [868c60b80c](https://github.com/jd/tenacity/commit/868c60b80cd84273bf15a8b3f5c2026776728e5f) | no | 18 | 3 | 165 | 84 |

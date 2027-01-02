# Results in other languages

Written by `bench/languages.py --report` from the `.jsonl` files in `languages/`.

| | Projects | Commits | Broken | Lines judged | Can go | Median time | Longest |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Go | 3 | 8 | 0 | 280 | 49 (18%) | 118 s | 274 s |
| JavaScript | 2 | 6 | 0 | 124 | 30 (24%) | 64 s | 135 s |
| TypeScript | 4 | 12 | 0 | 643 | 190 (30%) | 89 s | 644 s |
| Rust | 3 | 9 | 0 | 260 | 33 (13%) | 73 s | 424 s |
| Java | 3 | 9 | 0 | 254 | 28 (11%) | 404 s | 586 s |
| C# | 3 | 9 | 0 | 345 | 25 (7%) | 436 s | 911 s |
| PHP | 3 | 9 | 0 | 162 | 10 (6%) | 9 s | 80 s |
| Ruby | 3 | 9 | 0 | 230 | 22 (10%) | 42 s | 90 s |
| **All** | 24 | 71 | 0 | 2298 | 387 (17%) | 80 s | 911 s |

On projects it had never seen:

| | Projects | Commits | Broken | Lines judged | Can go | Median time | Longest |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Go | 1 | 3 | 0 | 65 | 34 (52%) | 50 s | 94 s |
| JavaScript | 1 | 3 | 0 | 76 | 15 (20%) | 19 s | 44 s |
| TypeScript | 1 | 3 | 0 | 110 | 13 (12%) | 409 s | 452 s |
| Rust | 1 | 3 | 0 | 54 | 1 (2%) | 575 s | 602 s |
| Java | 1 | 3 | 0 | 67 | 2 (3%) | 423 s | 431 s |
| C# | 1 | 3 | 0 | 255 | 14 (5%) | 312 s | 384 s |
| PHP | 1 | 3 | 0 | 88 | 23 (26%) | 11 s | 60 s |
| Ruby | 1 | 3 | 0 | 282 | 34 (12%) | 38 s | 173 s |
| **All** | 8 | 24 | 0 | 997 | 136 (14%) | 161 s | 602 s |

Commits left out, as they are in our environment: many tests fail (7), no test passes (5), the build fails (2), setup (2), no test runs the files (1).

| Project | Commit | Judged | Can go | Tests | Seconds | Complete |
| --- | --- | --- | --- | --- | --- | --- |
| gin | [192ac89eef](https://github.com/gin-gonic/gin/commit/192ac89eefc1c30f7c97ae48a9ffb1c6f1c8c8bc) | 18 | 1 | 674 | 73 | yes |
| gin | [440eb14ab8](https://github.com/gin-gonic/gin/commit/440eb14ab8ed503d4a31dfecc9946a90cd73b955) | 33 | 8 | 610 | 214 | yes |
| gin | [688a429d19](https://github.com/gin-gonic/gin/commit/688a429d19d8c804447bb889d3635e2c31a5564d) | 6 | 0 | 559 | 13 | yes |
| chi | [1576723359](https://github.com/go-chi/chi/commit/15767233591fd4267ae99d05299fa3807c375cdd) | 10 | 0 | 271 | 68 | yes |
| chi | [29164f023b](https://github.com/go-chi/chi/commit/29164f023bf9319e74d5961a21a712653bb98c83) | 18 | 4 | 268 | 163 | yes |
| chi | [3b171578ca](https://github.com/go-chi/chi/commit/3b171578ca44dfd75ca3c5cbddc7b44c600a7b49) | 90 | 6 | 254 | 274 | yes |
| cobra | [24ada7fe71](https://github.com/spf13/cobra/commit/24ada7fe71e3a3a8741dd52e0a7fc3b97450535a) | 13 | 2 | 386 | 27 | yes |
| cobra | [611e16c322](https://github.com/spf13/cobra/commit/611e16c322e3b0413a9ba4e489fcd98ef904e406) | 92 | 28 | 375 | 180 | yes |
| express | [0867302ddb](https://github.com/expressjs/express/commit/0867302ddbde0e9463d0564fea5861feb708c2dd) | 11 | 5 | 1261 | 14 | yes |
| express | [8d3860859a](https://github.com/expressjs/express/commit/8d3860859ac1cf6b3fe886079cf2961ced5e188c) | 15 | 5 | 1309 | 135 | yes |
| express | [7fca6d4379](https://github.com/expressjs/express/commit/7fca6d437993883852cf7904d5dbf8e66ee6bbd5) | 11 | 7 | 1310 | 70 | yes |
| commander | [b9ca390624](https://github.com/tj/commander.js/commit/b9ca39062455d25b564269e832372c87a6569f8a) | 11 | 1 | 1110 | 47 | yes |
| commander | [09244af7ab](https://github.com/tj/commander.js/commit/09244af7ab71d4241bb9566380db7fd56eceb969) | 16 | 2 | 1106 | 58 | yes |
| commander | [c324ea3d70](https://github.com/tj/commander.js/commit/c324ea3d70e00d8cff6d14edde4366af1ed3b7c3) | 60 | 10 | 1359 | 102 | yes |
| zustand | [bf6e60aa0f](https://github.com/pmndrs/zustand/commit/bf6e60aa0f1813c3a8a7ad570b5710039a052c72) | 157 | 24 | 289 | 114 | yes |
| zustand | [e33b194cb2](https://github.com/pmndrs/zustand/commit/e33b194cb216f400bd5a54f8e428103d449b1c64) | 12 | 3 | 241 | 33 | yes |
| zustand | [9525f9264d](https://github.com/pmndrs/zustand/commit/9525f9264d05f7c0e067c6aaf4e42c357680058b) | 12 | 1 | 179 | 20 | yes |
| immer | [d3bc436d0f](https://github.com/immerjs/immer/commit/d3bc436d0f39dd9c273f1fad3061c17f73ffd82a) | 18 | 1 | 3615 | 46 | yes |
| immer | [89bfe4e812](https://github.com/immerjs/immer/commit/89bfe4e81257b2c849510f5122f3e2e6e0e564fe) | 36 | 2 | 4297 | 64 | yes |
| immer | [7f2fb744f5](https://github.com/immerjs/immer/commit/7f2fb744f5aaf3f03275335fbbb694c3eef19901) | 11 | 0 | 4542 | 23 | yes |
| marked | [5d8e2340d7](https://github.com/markedjs/marked/commit/5d8e2340d78c25c611e1d8215b302fd48f01a601) | 13 | 0 | 1247 | 120 | yes |
| marked | [1ce59ea827](https://github.com/markedjs/marked/commit/1ce59ea827272b5d067f1e06d3ee4a1d52b1d9bb) | 202 | 144 | 1009 | 644 | no |
| marked | [1f579f7628](https://github.com/markedjs/marked/commit/1f579f76289f2c4a350d0954d343bef08f8e4658) | 10 | 1 | 1019 | 198 | yes |
| hono | [e6d253d96f](https://github.com/honojs/hono/commit/e6d253d96fcbfb079ee6313d67d62c0fed84cb2d) | 13 | 0 | 2133 | 62 | yes |
| hono | [45ba3bf9e3](https://github.com/honojs/hono/commit/45ba3bf9e3dff8e4bd85d6b47d4b71c8d6c66bef) | 28 | 2 | 2994 | 151 | yes |
| hono | [6837649cd1](https://github.com/honojs/hono/commit/6837649cd104b1886e6cb6653bf26d0700c4c3e6) | 131 | 12 | 2498 | 153 | yes |
| fd | [f85a73ac4e](https://github.com/sharkdp/fd/commit/f85a73ac4e8ba013196517f24fcf7e59cfe24ebc) | 15 | 2 | 292 | 73 | yes |
| fd | [d05a718be5](https://github.com/sharkdp/fd/commit/d05a718be5f4427da4aced6948362abc7d9f6c5a) | 12 | 0 | 239 | 42 | yes |
| fd | [63a7d85d26](https://github.com/sharkdp/fd/commit/63a7d85d267ce1d062cb151ecdc3cb1ec3a6e95a) | 13 | 0 | 257 | 43 | yes |
| json | [3faae037e9](https://github.com/serde-rs/json/commit/3faae037e9b025a656464d61a05988915488e291) | 25 | 10 | 207 | 74 | yes |
| json | [d86703f33d](https://github.com/serde-rs/json/commit/d86703f33dc5a1569df8a164bc800b23e905a49f) | 11 | 10 | 206 | 35 | yes |
| json | [168ef4bb14](https://github.com/serde-rs/json/commit/168ef4bb14fdd4a28787b1cb025d8f28f12eecb3) | 18 | 10 | 208 | 48 | yes |
| just | [362667f536](https://github.com/casey/just/commit/362667f5361f225bd55f182a8462b216559bfa34) | 91 | 0 | 1990 | 424 | yes |
| just | [94f3231055](https://github.com/casey/just/commit/94f3231055c9e8f98048888bb915ff035d0d9786) | 53 | 0 | 2198 | 351 | yes |
| just | [76080cfdc9](https://github.com/casey/just/commit/76080cfdc9638b398cfc074294cec4ea9ed7231f) | 22 | 1 | 1951 | 348 | yes |
| gson | [d9b5079eaa](https://github.com/google/gson/commit/d9b5079eaa4567219771bba6d04289cf45c7589b) | 49 | 2 | 2353 | 484 | yes |
| gson | [2549ba93fc](https://github.com/google/gson/commit/2549ba93fc48f4c29f1a5c82553ce666712f183a) | 49 | 2 | 4612 | 411 | yes |
| gson | [b9c70acc46](https://github.com/google/gson/commit/b9c70acc46c0b950bba2571406b94d00bca4d208) | 15 | 2 | 4799 | 387 | yes |
| jsoup | [2cc74b6f92](https://github.com/jhy/jsoup/commit/2cc74b6f926ce800674b49fc0628fddd4b780b4f) | 33 | 12 | 1785 | 572 | yes |
| jsoup | [17bb839aa5](https://github.com/jhy/jsoup/commit/17bb839aa5aa1519c729d78656d18adefee730cf) | 18 | 2 | 2157 | 292 | yes |
| jsoup | [91b5a56c63](https://github.com/jhy/jsoup/commit/91b5a56c63a9f8dca761b4cab959977fcd3308fd) | 21 | 2 | 1322 | 325 | yes |
| commons-csv | [da7ebc4ed7](https://github.com/apache/commons-csv/commit/da7ebc4ed753e0db39bac2a5e1aac66b8561f10d) | 41 | 0 | 1665 | 586 | no |
| commons-csv | [bbdfad7731](https://github.com/apache/commons-csv/commit/bbdfad773199ec4edeb64b70b85e256ea7687852) | 17 | 3 | 936 | 404 | yes |
| commons-csv | [fd6b8082b5](https://github.com/apache/commons-csv/commit/fd6b8082b5a45dee4538c7ee6cb0d80b8ca10018) | 11 | 3 | 1715 | 334 | yes |
| FluentValidation | [f0d51d2109](https://github.com/FluentValidation/FluentValidation/commit/f0d51d2109b04aa35f0119a715ef6ab413765263) | 20 | 0 | 864 | 137 | yes |
| FluentValidation | [5c36e71f6b](https://github.com/FluentValidation/FluentValidation/commit/5c36e71f6b43d02758e4d04c0709cc392594d385) | 33 | 0 | 864 | 436 | yes |
| FluentValidation | [1726f06f6b](https://github.com/FluentValidation/FluentValidation/commit/1726f06f6bd24343b90c5c6d402fe1aee51cbe52) | 33 | 0 | 865 | 244 | yes |
| markdig | [a973d0e430](https://github.com/xoofx/markdig/commit/a973d0e43097c2e7a035f9773c642b761d4abfcb) | 10 | 0 | 7072 | 92 | yes |
| markdig | [14cd25c744](https://github.com/xoofx/markdig/commit/14cd25c744d282b89f3d72b1780d083d4208b8b8) | 140 | 17 | 3561 | 604 | yes |
| markdig | [d7f13b03cf](https://github.com/xoofx/markdig/commit/d7f13b03cf77d7abadf70c5b9aa310991d5fcfe7) | 18 | 2 | 3400 | 134 | yes |
| CsvHelper | [ce6c8e6b26](https://github.com/JoshClose/CsvHelper/commit/ce6c8e6b2692433653e3e00f103dd4567f042d20) | 26 | 5 | 1053 | 811 | no |
| CsvHelper | [068ee8b4a0](https://github.com/JoshClose/CsvHelper/commit/068ee8b4a098ef7af6eca2955412818fec7248b9) | 11 | 1 | 1417 | 911 | yes |
| CsvHelper | [f2c6504e9f](https://github.com/JoshClose/CsvHelper/commit/f2c6504e9f17a161586592119997a966ee873747) | 54 | 0 | 1463 | 545 | no |
| monolog | [b68d165f6e](https://github.com/Seldaek/monolog/commit/b68d165f6e9fe355967ea5d59da48cb0985b25bd) | 39 | 5 | 1365 | 80 | yes |
| monolog | [fde8b934ee](https://github.com/Seldaek/monolog/commit/fde8b934ee2744738bfa4394b76ba45a56b70da6) | 23 | 0 | 1170 | 25 | yes |
| monolog | [47e301d3e2](https://github.com/Seldaek/monolog/commit/47e301d3e268d39e3c9802782c5c16b7a9bba56d) | 12 | 3 | 1102 | 67 | yes |
| PHP-Parser | [c9d0b6c9f2](https://github.com/nikic/PHP-Parser/commit/c9d0b6c9f2c2c323661d31f7c81a26bf479ae3ff) | 18 | 1 | 1796 | 5 | yes |
| PHP-Parser | [66d5018bb7](https://github.com/nikic/PHP-Parser/commit/66d5018bb758a1f5924452f96c25a19c955b9f2d) | 11 | 0 | 1842 | 2 | yes |
| PHP-Parser | [cde9bab3bb](https://github.com/nikic/PHP-Parser/commit/cde9bab3bb5a5ddaf513d2093ef33000a9f11fc9) | 13 | 0 | 1757 | 3 | yes |
| commonmark | [053ebd388e](https://github.com/thephpleague/commonmark/commit/053ebd388ee6f7d55d1aaa204c5fe1c2f92b7b96) | 10 | 0 | 4399 | 7 | yes |
| commonmark | [ded3f67e91](https://github.com/thephpleague/commonmark/commit/ded3f67e91d3da5f70f1be143e507818d545f8e5) | 26 | 0 | 4168 | 9 | yes |
| commonmark | [9685e961ca](https://github.com/thephpleague/commonmark/commit/9685e961caaadf6256a719c63e8a06fb2cf5e92a) | 10 | 1 | 6902 | 35 | yes |
| faraday | [573827e22b](https://github.com/lostisland/faraday/commit/573827e22bd3c02c45e40dc921af6c953785d350) | 16 | 0 | 701 | 32 | yes |
| faraday | [b9abe73689](https://github.com/lostisland/faraday/commit/b9abe7368968832a215a07f281c12d7b19512245) | 82 | 6 | 1150 | 90 | yes |
| faraday | [c6988a8407](https://github.com/lostisland/faraday/commit/c6988a840738760fae1a40d653fa2ccd0da425b9) | 16 | 0 | 580 | 14 | yes |
| rack | [263c86766d](https://github.com/rack/rack/commit/263c86766dd900e5f89c954715a15e21e695e00e) | 11 | 2 | 1200 | 56 | yes |
| rack | [07de23cdef](https://github.com/rack/rack/commit/07de23cdefe96f9565261e458ed7f6ff7d25a788) | 31 | 2 | 1290 | 83 | yes |
| rack | [c8966d083d](https://github.com/rack/rack/commit/c8966d083db4957e36654d11c68d60a0ef5dbcd4) | 20 | 1 | 1085 | 35 | yes |
| grape | [28650585c1](https://github.com/ruby-grape/grape/commit/28650585c180d64f9b5e00b56d6ed07380ab709f) | 21 | 9 | 2347 | 63 | yes |
| grape | [7b96beea14](https://github.com/ruby-grape/grape/commit/7b96beea14ae5749b24746de59ccf796510ddddd) | 10 | 0 | 3149 | 24 | yes |
| grape | [adabadb6b2](https://github.com/ruby-grape/grape/commit/adabadb6b2bdbfb9945d2eca7e6250722fe67e13) | 23 | 2 | 3087 | 42 | yes |
| cli | [8e4a757f82](https://github.com/urfave/cli/commit/8e4a757f8287580ac12b8adf995ffda3eddaf73f) | 12 | 0 | 2296 | 94 | yes |
| cli | [d0309f1b32](https://github.com/urfave/cli/commit/d0309f1b32096a96b166cc219418d2d787772721) | 11 | 4 | 720 | 38 | yes |
| cli | [30c5a98dd2](https://github.com/urfave/cli/commit/30c5a98dd2ca632588185b7acfd91bacb753dc75) | 42 | 30 | 903 | 50 | yes |
| validator | [cbef5088f0](https://github.com/validatorjs/validator.js/commit/cbef5088f02d36caf978f378bb845fe49bdc0809) | 32 | 6 | 292 | 44 | yes |
| validator | [a41c8deb6c](https://github.com/validatorjs/validator.js/commit/a41c8deb6c035c44c23bc1883316e25215acdf54) | 32 | 3 | 260 | 17 | yes |
| validator | [19f11cf776](https://github.com/validatorjs/validator.js/commit/19f11cf77685652d15ed516b1ecdaf477a5ee89b) | 12 | 6 | 252 | 19 | yes |
| zod | [0a76f3d7ba](https://github.com/colinhacks/zod/commit/0a76f3d7ba299084e505b55fe7adf65262e86c79) | 52 | 1 | 3962 | 409 | yes |
| zod | [7dd7484802](https://github.com/colinhacks/zod/commit/7dd7484802b1351c8b81d3d523aadd876fcdf73e) | 38 | 9 | 2745 | 269 | yes |
| zod | [f101d8cada](https://github.com/colinhacks/zod/commit/f101d8cada31bd99f2df5d5ce094c95b209b2950) | 20 | 3 | 4860 | 452 | yes |
| chrono | [2e1cd2f5fa](https://github.com/chronotope/chrono/commit/2e1cd2f5fa942949a20735118379d0e48dced868) | 12 | 0 | 458 | 602 | no |
| chrono | [3016c30014](https://github.com/chronotope/chrono/commit/3016c30014064bd1c67d285bd23c9e232b9efb80) | 32 | 0 | 418 | 575 | yes |
| chrono | [7c4bf0b578](https://github.com/chronotope/chrono/commit/7c4bf0b5780f3f1391516a5eb12d58fa7ea67f23) | 10 | 1 | 415 | 422 | yes |
| commons-cli | [a70f96b01e](https://github.com/apache/commons-cli/commit/a70f96b01ef2a8f714a57c188610ea3e965361e9) | 31 | 0 | 738 | 390 | yes |
| commons-cli | [017364bf2d](https://github.com/apache/commons-cli/commit/017364bf2dbd24579056a8570db30e6535bf1623) | 17 | 1 | 1397 | 431 | yes |
| commons-cli | [065c933b5d](https://github.com/apache/commons-cli/commit/065c933b5d0d19b55c523bab5d122fcdc3510a56) | 19 | 1 | 1369 | 423 | yes |
| serilog | [6e6507c4f0](https://github.com/serilog/serilog/commit/6e6507c4f05acb2a1249444cf7bcda7d31524096) | 14 | 0 | 802 | 149 | yes |
| serilog | [5844a9f6fa](https://github.com/serilog/serilog/commit/5844a9f6fa3fca56dab8175700ec5128cb3cbd4a) | 27 | 13 | 793 | 384 | yes |
| serilog | [796456dcb4](https://github.com/serilog/serilog/commit/796456dcb4d7a776c14124cd27be022ee811b500) | 214 | 1 | 19 | 312 | yes |
| phpdoc-parser | [8ce0d65bcd](https://github.com/phpstan/phpdoc-parser/commit/8ce0d65bcdd2c7f1c494746f4d1ee50d056f48fc) | 48 | 14 | 3534 | 60 | yes |
| phpdoc-parser | [b9e61a61e3](https://github.com/phpstan/phpdoc-parser/commit/b9e61a61e39e02dd90944e9115241c7f7e76bfd8) | 24 | 7 | 3708 | 11 | yes |
| phpdoc-parser | [af8e840551](https://github.com/phpstan/phpdoc-parser/commit/af8e840551031d254cfdb3a18a62c3470a309c10) | 16 | 2 | 1788 | 7 | yes |
| liquid | [4e5198ba69](https://github.com/Shopify/liquid/commit/4e5198ba695580bd2975bda01dc8af564c31e54e) | 67 | 10 | 1062 | 38 | yes |
| liquid | [8ecb703d4d](https://github.com/Shopify/liquid/commit/8ecb703d4d5adb1a2b0c8b3d2510e21d018ee8d3) | 157 | 23 | 814 | 173 | yes |
| liquid | [4b65a28722](https://github.com/Shopify/liquid/commit/4b65a287229599f09f5df5fe1a322e1ef44a25f7) | 58 | 1 | 864 | 19 | yes |

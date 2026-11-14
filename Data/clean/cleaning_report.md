# Product cleaning report

- Source: `Data\source\ZeroFat_Main_Products.xlsx`
- Sheet: `Main Products`
- Source rows: **229**
- Products: **197**
- Variants: **229**
- Categories: **10**

## Grouping rule

Rows with the same normalized product name, brand and category become one product. Each source row is kept as a variant with its own price, size, flavor, SKU and product URL.

## Placeholders cleared

| Field | Cells |
| --- | ---: |
| Available Sizes | 58 |
| Flavor | 136 |
| Ingredients | 229 |
| Specifications | 68 |
| Suitable For | 37 |
| Warnings | 38 |

## Reconciliation

| Check | Expected | Actual | Result |
| --- | ---: | ---: | --- |
| Source rows | 229 | 229 | OK |
| Excluded + rows = store total | 372 | 372 | OK |
| Category counts | - | - | OK |
| Brand counts | - | - | OK |

## Products per category

| Category | Products | Variants |
| --- | ---: | ---: |
| Amino Acids (منتجات الأحماض الأمينية) | 8 | 8 |
| Carbohydrates (منتجات الكارب) | 9 | 10 |
| Creatine (منتجات الكرياتين) | 30 | 40 |
| Fat Burners (منتجات حوارق الدهون) | 7 | 7 |
| Mass Gainer (منتجات الماس جينر) | 9 | 11 |
| Pre-Workout & Energy (منتجات محفزات الطاقة) | 24 | 25 |
| Snacks (سناكس) | 26 | 28 |
| Sports Accessories (أكسسوارات رياضية) | 32 | 39 |
| Vitamins & Minerals (منتجات الفيتامينات والمعادن) | 24 | 24 |
| Whey Protein (منتجات واي بروتين) | 28 | 37 |

## Products per brand

| Brand | Products |
| --- | ---: |
| أبو عوف (Abu Auf) | 1 |
| أزجارد (Azgard) | 5 |
| إيه إس إن (ASN) | 2 |
| إيه بي إي (Applied Nutrition) | 1 |
| انترا برو (Intra Pro) | 1 |
| اوبتيموم نيوترشن (Optimum Nutrition) | 2 |
| اورجانيك نيشن (Organic Nation) | 35 |
| بلاتنيوم (Platinum) | 1 |
| بوبس بيك (Bob's Bake) | 1 |
| تراكتور (Tractor) | 7 |
| تشالنجر نيوترشن (Challenger Nutrition) | 2 |
| دايماتيز (Dymatize) | 1 |
| دوريان (DY Nutrition) | 2 |
| دوزوفا (Dozova) | 1 |
| دي واي (DY Nutrition) | 1 |
| رول وان (Rule One) | 1 |
| ريد ريكس (Red Rex) | 17 |
| زيرو فات (Zero Fat) | 21 |
| زيرو فات سبليمتس (Zero Fat Supplements) | 25 |
| سترونج ماسل (Strong Muscle) | 5 |
| سكيلتون نيوتريشن (Skeleton Nutrition) | 3 |
| فرتكس (Vertex) | 3 |
| كريا إكس (Crea-X) | 3 |
| كريا باور (Crea Power) | 2 |
| كيب جوينج (Keep Going) | 1 |
| مارفيلوس نيوتريشن (Marvelous Nutrition) | 4 |
| ماس ميكر (Mass Maker) | 1 |
| ماسل ادد (Muscle Add) | 11 |
| ماسل تك (MuscleTech) | 2 |
| ماسل سيد (Muscle Seed) | 18 |
| نوفوجين (Novogen) | 5 |
| نيتشرستا (Naturesta) | 2 |
| نيكسس (Nexus) | 1 |
| نيوتركس (Nutrex) | 3 |
| هيدروكس كات (Hydroxycut) | 1 |
| وان رو (One Row) | 1 |
| ويلنس (Wellness) | 1 |
| يافا لابس (Yava Labs) | 3 |

## Price notes

- row 119: price range '125 - 140' kept as min/max

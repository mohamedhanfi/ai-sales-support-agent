# Product cleaning report

- Source sheet: `Main Products`
- Source rows: **229**
- Products: **197**
- Variants: **229**
- Categories: **10**
<<<<<<< HEAD
- Store-identity masking: **off**
=======
>>>>>>> 60b44864bd015d5fd76138d058efbc119eb605e6

## Grouping

Rows sharing a canonical brand key and a normalized product name become one product. Each source row is one variant and keeps its own size, price, flavors and URL.

## Placeholders nulled

| Field | Cells |
| --- | ---: |
| Available Sizes | 58 |
| Flavor | 136 |
| Ingredients | 229 |
| Specifications | 68 |
| Suitable For | 37 |
| Warnings | 38 |

## Reconciliation against `ملخص` and `Brands`

| Check | Result |
| --- | --- |
| Source rows = summary file rows | OK |
| Rows + excluded = store total | OK |
| Per-category counts | OK |
| Per-brand counts | OK |

## Products per category

| Category | Products | Variants |
| --- | ---: | ---: |
| amino_acids | 8 | 8 |
| carbohydrates | 9 | 10 |
| creatine | 30 | 40 |
| fat_burners | 7 | 7 |
| mass_gainer | 9 | 11 |
| pre_workout_energy | 24 | 25 |
| snacks | 26 | 28 |
| sports_accessories | 32 | 39 |
| vitamins_minerals | 24 | 24 |
| whey_protein | 28 | 37 |

## Brands after canonicalization

| Brand | Products | Variants |
| --- | ---: | ---: |
| أبو عوف | 1 | 1 |
| أزجارد | 5 | 6 |
| إيه إس إن | 2 | 2 |
| إيه بي إي | 1 | 1 |
| انترا برو | 1 | 2 |
| اوبتيموم نيوترشن | 2 | 4 |
| اورجانيك نيشن | 35 | 37 |
| بلاتنيوم | 1 | 1 |
| بوبس بيك | 1 | 1 |
| تراكتور | 7 | 10 |
| تشالنجر نيوترشن | 2 | 2 |
| دايماتيز | 1 | 2 |
| دوريان | 3 | 3 |
| دوزوفا | 1 | 1 |
| رول وان | 1 | 1 |
| ريد ريكس | 17 | 17 |
| زيرو فات | 21 | 22 |
| زيرو فات سبليمتس | 25 | 31 |
| سترونج ماسل | 5 | 5 |
| سكيلتون نيوتريشن | 3 | 4 |
| فرتكس | 3 | 3 |
| كريا إكس | 3 | 4 |
| كريا باور | 2 | 3 |
| كيب جوينج | 1 | 1 |
| مارفيلوس نيوتريشن | 4 | 4 |
| ماس ميكر | 1 | 1 |
| ماسل ادد | 11 | 16 |
| ماسل تك | 2 | 2 |
| ماسل سيد | 18 | 20 |
| نوفوجين | 5 | 8 |
| نيتشرستا | 2 | 2 |
| نيكسس | 1 | 2 |
| نيوتركس | 3 | 3 |
| هيدروكس كات | 1 | 1 |
| وان رو | 1 | 1 |
| ويلنس | 1 | 2 |
| يافا لابس | 3 | 3 |

## Brand merges

- `dy_nutrition` ← ['دوريان (DY Nutrition)', 'دي واي (DY Nutrition)'] (canonical: دوريان / DY Nutrition)

## Price warnings

- row 119: price '125 - 140' stored as NULL (ambiguous price range)

## Subtypes

| Subtype | Products |
| --- | ---: |
| beef | 2 |
| casein | 2 |
| hcl | 3 |
| hydrolyzed | 1 |
| isolate | 9 |
| monohydrate | 18 |
| whey | 25 |

## Ambiguous subtype assignments (for review)

- X-Triple كرياتين + تورين + أملاح معدنية (`crea_x`): creatine form not stated in the name → -
- كريا ريد (`tractor`): creatine form not stated in the name → -
- كرياتين Crea-X (`crea_x`): creatine form not stated in the name → -
- كرياتين Creaa-X (`crea_x`): creatine form not stated in the name → -
- كرياتين MARVELOUS (`marvelous_nutrition`): creatine form not stated in the name → -
- كرياتين رول وان (`rule_one`): creatine form not stated in the name → -
- كرياتين فرتكس (`vertex`): creatine form not stated in the name → -
- كرياتين كريا باور (`crea_power`): creatine form not stated in the name → -
- كرياتين يافا لابس (`yava_labs`): creatine form not stated in the name → -
- بروتين ريد ريكس أول إن (`red_rex`): no explicit protein keyword; whey inferred from category → whey

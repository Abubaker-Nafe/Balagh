# Demo municipal priority policy

Version 1.0. This policy is for Balagh's synthetic road and water reports. The worker records recommendations for authorized staff review. Staff set the official priority.

## 1. Applying the rules

Use the most urgent rule whose full conditions are supported by the report evidence. Keep the confirmed description and AI photo observation as separate evidence sources. A photo observation can support a visible condition and is subject to staff review. Insufficient or conflicting evidence calls for manual review. A school reference alone leaves school access unresolved. A clearly blocked sole emergency route can support Critical even if school access is unresolved.

## 2. Emergency access

| Section and rule | Conditions | Suggested priority |
| --- | --- | --- |
| 2.1 `DEMO-EMERGENCY` | The confirmed description explicitly describes the only route for emergency vehicles as blocked. | Critical |

## 3. Water issues

| Section and rule | Conditions | Suggested priority |
| --- | --- | --- |
| 3.1 `DEMO-WATER-SCHOOL` | The evidence describes a water leak and explicitly describes blocked school access. | High |
| 3.2 `DEMO-WATER-LEAK` | The evidence explicitly describes a water leak. | Medium |

## 4. Road issues

| Section and rule | Conditions | Suggested priority |
| --- | --- | --- |
| 4.1 `DEMO-ROADS-SCHOOL` | The evidence describes road-surface damage and explicitly describes blocked school access. | High |
| 4.2 `DEMO-ROADS-DAMAGE` | The evidence explicitly describes road-surface damage, such as a pothole. | Low |

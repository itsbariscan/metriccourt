# MetricCourt — demo videosu çekim rehberi

Hedef **2:50**, kesin sınır **3:00**. Anlatım İngilizce ve kendi sesinle, kayıt canlı ekran kaydı.
Aşağıdaki her şey gerçek stack üzerinde çalışıyor — mockup yok, önceden hazırlanmış çıktı yok.

---

## 1. Kayıt öncesi hazırlık

### 1.1 Stack ayakta mı

```bash
cd ~/Documents/hackathons/metriccourt
curl -s -o /dev/null -w 'GMS %{http_code}\n'      --max-time 5 http://localhost:8080/health
curl -s -o /dev/null -w 'Frontend %{http_code}\n' --max-time 5 http://localhost:9002
curl -s -o /dev/null -w 'Agent %{http_code}\n'    --max-time 5 http://localhost:8100
```

Üçü de `200` olmalı. Agent kapalıysa:

```bash
ANALYTICS_AGENT_CONFIG_DIR=~/Documents/hackathons/metriccourt-aa/aa_config \
  ~/Documents/hackathons/metriccourt-aa/aa_venv/bin/analytics-agent start --port 8100
```

DataHub kapalıysa: `scripts/setup_datahub.sh` ardından `scripts/demo_up.sh` (yavaş — birkaç dakika).

### 1.2 Katalogu "messy" duruma döndür

**Before** beat'i ancak MetricCourt'un metadata'sı gerçekten yoksa dürüst olur. Her çekimden önce
çalıştır:

```bash
ANALYTICS_AGENT_CONFIG_DIR=~/Documents/hackathons/metriccourt-aa/aa_config \
METRICCOURT_ANALYTICS_AGENT_BIN=~/Documents/hackathons/metriccourt-aa/aa_venv/bin/analytics-agent \
PYTHONPATH=src .venv/bin/python scripts/wp14_agent_loop.py --reset-only
```

Tuttuğunu doğrula — üçü de boş dönmeli:

```bash
.venv/bin/python -c "
from datahub.ingestion.graph.client import DataHubGraph, DatahubClientConfig
from datahub.metadata.schema_classes import GlobalTagsClass, GlossaryTermsClass, StructuredPropertiesClass
g=DataHubGraph(DatahubClientConfig(server='http://localhost:8080'))
u='urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt.metriccourt.analytics.fct_revenue,DEV)'
print('tags :', g.get_aspect(u,GlobalTagsClass))
print('terms:', g.get_aspect(u,GlossaryTermsClass))
print('props:', g.get_aspect(u,StructuredPropertiesClass))
"
```

### 1.3 Sekmeleri kayıttan **önce** bu sırayla aç

| Sekme | URL | Kullanıldığı yer |
|---|---|---|
| **B1** | `http://localhost:9002/search?query=revenue&filter_entity___false___EQUAL___0=DATASET` | Beat 1 |
| **C** | `http://localhost:8100` | Beat 2 ve 5 |
| **D** | `file://…/metriccourt/runs/demo_final/index.html` | Beat 3 |
| **B2** | `http://localhost:9002/dataset/urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt.metriccourt.analytics.fct_revenue,DEV)` | Beat 4 |

Uzun arama URL'inin sebebi: DataHub'ın düz `revenue` araması **kolon** eşleşmelerini de döndürüyor —
35 sonuç çıkıyor, dördü `revenue_month` adlı kolon. URL'deki `Entity Type = Datasets` filtresi bunu
tam 12'ye indiriyor: `fct_revenue` ve beş `rev_*` modeli, her biri dbt ve PostgreSQL sibling'iyle.
Aynı filtreyi `Type` menüsünden uygulamak fazladan bir Apply tıklaması istiyor — kamerada
uğraşılacak şey değil.

DataHub girişi sorarsa: `datahub` / `datahub`. Hem dataset hem container sayfasındaki onboarding
turları bu makinede kapatıldı.

### 1.4 Terminal ve masaüstü

- Terminal repo kökünde, font **16–18pt**'ye çıkarılmış (`Cmd +`). 12pt 1080p'de okunmuyor.
- Rahatsız Etmeyin açık. Ekranda kimlik bilgisi, alakasız sekme, dağınık masaüstü olmasın.

### 1.5 Kaydı başlat

`Cmd + Shift + 5` → **Options**:

- **Microphone → mikrofonunu seç.** Bunu atlarsan tüm çekim sessiz çıkar. En sık yapılan hata.
- Save to → Desktop

Sonra **Record Entire Screen** → **Record**.

---

## 2. Altı beat

### Beat 1 · 0:00–0:22 — Suçlama  *(sekme B1)*

Filtreli arama zaten ekranda: `fct_revenue`, `rev_items`, `rev_gross`, `rev_growth`, `rev_ops`,
`rev_pay`.

> "Six models in this catalog compute something called revenue. They return different numbers, and
> the catalog doesn't say which one is right — or why the others disagree. That's a half-day of SQL
> archaeology every time somebody asks.
>
> MetricCourt puts them on trial: it proves mechanically why they diverge, writes one canonical
> definition back into DataHub, and DataHub's own agent answers from it. Here's the before."

İstersen, kartlardaki `dbt:canonical_metric` / `dbt:planted_divergence` çiplerini göstererek:

> "dbt's own tags are here — but a tag doesn't tell you the definition."

### Beat 2 · 0:22–0:50 — Agent, öncesi  *(sekme C)*

Yeni konuşma. Birebir şunu yaz:

```
What was total revenue in January and February 2024?
```

Cevap **~25–40 sn** sürüyor. Kaydı duraklat ya da montajda kes. Cevap gelince alttaki kalite
şeridindeki **yazılı gerekçeyi** göster.

> "Here's DataHub's own Analytics Agent asking the same thing against that catalog. It answers — but
> read its own quality reason: no canonical definition, nothing that says which of these is the one."

⚠️ **Gerekçeyi** oku, sayıyı asla. Before skoru aynı reset'lerde 2 ile 5 arasında ölçüldü.

### Beat 3 · 0:50–1:35 — Duruşma  *(terminal, sonra sekme D)*

```bash
PYTHONPATH=src .venv/bin/python -m metriccourt.cli run \
  --metric revenue \
  --config configs/metriccourt.demo.yml \
  --manifest demo/dbt/target/manifest.json \
  --no-llm --write-back --out runs/demo_final
```

~9 sn sürüyor. Log akışını göster.

> "MetricCourt puts every candidate on trial. It parses each model's compiled SQL with SQLGlot and
> diffs it against the canonical definition across five deterministic patterns — filter, join grain,
> time window, aggregation, source table. Rules produce the verdicts. The language model only writes
> the prose, and `--no-llm` turns it off without changing a single verdict."

Sekme D'ye geç, yenile (`Cmd R`), kaydır: Findings → The ruling → `rev_ops` kartı.

> "The evidence is the actual SQL fragment. `rev_ops` is missing the test-account and refund filters.
> `rev_items` joins to line items and fans out the grain. Not a guess — a proof you can re-derive."

### Beat 4 · 1:35–2:10 — Hüküm  *(sekme B2)*

Yenile. Sağ panelde artık `metric_canonical` tag'i ve `revenue` term'i görünüyor. **Properties**
sekmesine geç ve `metriccourt (5)` grubunu aç, `Canonical SQL` görünsün.

> "Then it writes one canonical definition back into DataHub — through shipped primitives: a glossary
> term, tags, a documentation block, and a `canonical_sql` structured property. Every write is
> verified by read-back, and running it twice changes nothing."

İstersen: `rev_ops` sayfasını açıp `metric_nonconforming` tag'ini göster.

### Beat 5 · 2:10–2:45 — Agent, sonrası  *(sekme C)*

**Yeni** bir konuşma başlat — eskisine devam etme. Aynı soru. Yine ~25–40 sn bekleme; yine duraklat
veya kes.

> "Same agent, same question, fresh conversation. Now it picks `fct_revenue`, cites the glossary
> definition MetricCourt wrote, and rejects the others by the non-conforming tag it can now see.
> Across eight full reset-and-rerun cycles, on two DataHub versions, that happened eight times out
> of eight."

O çekimde skor çipi 5/5 çıkarsa gösterebilirsin, ama senaryodaki iddia **8/8 seçme-ve-alıntılama**;
her koşuda geçerli olan o.

### Beat 6 · 2:45–2:55 — Kapanış

`https://github.com/itsbariscan/metriccourt` sayfasını göster.

> "Deterministic engine, real write-back, and the catalog's own agent answering from it. Open source,
> Apache 2.0."

Kaydı durdur: `Cmd + Ctrl + Esc`.

---

## 3. Bekleme sürelerini yönetme

| Adım | Gerçek süre |
|---|---|
| `metriccourt run --write-back` | ~9 sn |
| DataHub UI'ın yazımı göstermesi | yenileyince anında |
| Agent'ın cevap üretmesi | **~25–40 sn, iki kez** |

İki agent beklemesi tek başına 3 dakikalık videonun 60–80 saniyesi. Birini seç:

1. **Montajda kes** — kaydı sürdür, ölü zamanı sonradan at. En temiz yol.
2. **Hızlandır** — o segmenti 4x oynat, üstüne "~30 sn" yaz. Dürüst ve akıcı.
3. **Kaydı duraklat** — düşünürken durdur, cevap gelince devam et. En az montaj.

Cevabı önceden alıp canlıymış gibi gösterme. Gerçeği 30 saniye sürüyor, uydurulacak bir şey yok.

---

## 4. Kayıttan sonra

1. **Kırp** (QuickTime → Edit → Trim). Hedef ≤ 3:00; 2:50 ideal.
2. **YouTube'a yükle**, görünürlük **Unlisted** veya Public. Repo'ya dosya koymak şartı karşılamıyor —
   barındırılmış URL olmak zorunda.
3. **URL'i gizli pencerede aç**, oynadığını doğrula.
4. `docs/devpost_submission.md` içindeki **Field 8**'e yapıştır, sonra formu o dosyadan baştan sona
   doldur.
5. Galeri: `docs/evidence/gallery/` içinden yükle. **Önce `01`'i yükle** — Devpost ilk görseli
   thumbnail yapıyor.

---

## 5. Kamerada söylenmeyecekler

- **Sabit bir skor.** "Her after koşusu 5 alıyor" Temmuz'da quickstart `v1.5.0.6` üzerinde doğruydu;
  şu anki `v1.7.0` stack'inde after koşuları 4, 5, 5 ölçtü. İki sürümde de ayakta duran iddia
  seçme + alıntılama, 8/8. Ayrıntı: `docs/agent_loop_aug10.md`.
- **Herhangi bir before skoru** — aynı sebep, aynı reset'lerde 2 ile 5 arasında geziyor.
- **"Gerçek repo'larda bunları otomatik buluyor."** GitLab'da clusterer bulguları triyaja çıkardı
  (2709 model → 236 aday → 20 küme → 11 triyaj → 2 doğrulanmış). Diğer beş repo'da elle okumanın
  doğruladığı **13 bulgunun 0'ını** otomatik yakaladı. Gerçek repo konusu açılırsa aynen böyle söyle
  — `realworld/findings/round2_summary.md` içinde yazılı ve dürüst versiyonu bu.

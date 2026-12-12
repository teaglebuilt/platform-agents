# Validation Procedures by Kind

Each procedure defines the tool surfaces to search, the evidence to collect, and the failure modes to watch for. Run the procedure matching the inferred `kind` from `SKILL.md` Step 1.

---

## Software / SaaS / OSS validation

Three parallel checks, then synthesize.

### A. Commercial product search
- **`firecrawl_search`**: `"<idea keywords> site:producthunt.com"`, `"<idea> alternatives"`, `"<idea> vs"`, `"best <category> 2025"`, `"best <category> 2026"`
- **`firecrawl_scrape`** on top results — pull pricing, last update, customer count if visible
- **App stores** (if relevant): search Apple/Google Play, note review counts and last update

Collect per competitor: name, URL, pricing, last activity signal, 1-line differentiator.

### B. Open-source competitor scan
- **Use `search_repositories` / `search_code`** with the idea's domain keywords
- Note: stars, last commit date, contributor count, open-issue ratio (stalled vs. active)
- Check `npm` / `PyPI` / `crates.io` for relevant package names

A maintained 5k-star repo doing the same thing = `exists_mature`. An abandoned 200-star repo with stale issues = `exists_weak` (or no real existence).

### C. Demand signal
- **Use the `/skills/invent/references/pain-points.md` method (via `firecrawl_search`)** with subreddits relevant to the idea's audience
- **`firecrawl_search`**: `"I wish there was" <category>`, `"is there a tool for" <task>`, `site:news.ycombinator.com <keywords>`
- Note: how many *recent* posts (last 12 months), upvote counts, comment engagement

If demand search returns nothing recent, that's a signal too — either no one cares, or you're using the wrong keywords. Try synonyms before concluding.

### Failure modes to watch
- **Wrong keywords.** "AI-powered X" returns marketing fluff; search for the underlying job-to-be-done instead.
- **Brand-name collision.** "Notion alternative" includes a hundred clones; filter to actually-different products.
- **Free tier confusion.** Open-source ≠ no commercial competition; many OSS projects have a hosted SaaS competitor.

---

## Hardware / IoT validation

Hardware validation has more axes than software — existence, component availability, and manufacturability all matter.

### A. Finished-product search
- **`firecrawl_search`**: `"<idea> Amazon"`, `"<idea> Kickstarter"`, `"<idea> Indiegogo"`, `"<idea> review"`
- **`firecrawl_scrape`** Adafruit, SparkFun, Pimoroni catalogs for similar products
- **Note**: maker-community projects (Hackaday, Hackster.io) often predate commercial products — check those too

### B. Component-level existence (when finished product doesn't exist)
- Does an off-the-shelf module solve the sensing/compute/communication problem?
- **`firecrawl_search`**: `"<sensor type> I2C module"`, `"<protocol> dev board"`
- If yes → the "invention" is integration, not novel hardware → maybe doesn't need `/invent` at all
- If no → genuine gap; `/invent` is justified

### C. Crowdfunding / competitor signal
- Active Kickstarter or recently-funded campaign = strong competition + demand validation
- Failed/cancelled campaign = demand exists but execution is hard (useful signal)

### D. Demand signal
- **Use the `/skills/invent/references/pain-points.md` method (via `firecrawl_search`)** with relevant subs (r/homeassistant, r/arduino, r/raspberry_pi, domain-specific subs)
- Check maker forums (EEVblog, Hackaday comments)

### Failure modes to watch
- **Cheap-Chinese-Amazon trap.** Generic white-label products exist on Amazon for almost anything; presence there ≠ mature competition. Check reviews and brand consistency.
- **Maker project ≠ product.** A Hackaday writeup proves feasibility but is not commercial competition.
- **Components ≠ products.** Octopart has the chips; that doesn't mean someone built the product.

---

## Service business validation

### A. Direct competitor search
- **`firecrawl_search`**: `"<service> in <geography>"`, `"<service> agency"`, `"hire <service expert>"`
- **`firecrawl_scrape`** top results — pull positioning, pricing model (if visible), client testimonials
- **Local search** (if applicable): Yelp, Google Maps, industry directories

### B. Marketplace presence
- **Upwork / Fiverr** for freelance equivalent — high listing volume ≠ saturated; check whether top providers are booked out
- **Industry-specific marketplaces** (e.g., Toptal for tech, Clutch for agencies)

### C. Demand signal
- **Use the `/skills/invent/references/pain-points.md` method (via `firecrawl_search`)** with relevant subs (r/smallbusiness, r/Entrepreneur, industry-specific subs)
- LinkedIn searches for "looking for <service>" job posts
- Industry forums and trade publications

### Failure modes to watch
- **Geographic blinders.** A service market saturated in SF may be wide open in your city.
- **Price-floor competition.** Cheap competition isn't real competition if you target a different tier.
- **Productized vs. bespoke.** If everyone offers it bespoke, productizing it is the differentiation — that's `exists_weak`, not `exists_mature`.

---

## Mixed (software + hardware)

Run the **Software** procedure for the app/cloud side and the **Hardware** procedure for the device side. Then check the *integration* specifically:

- Does a competitor ship both, or do users have to glue together a third-party device + custom app?
- If glued, the integrated product is the gap, even if both pieces individually exist.

Merge the two procedure outputs into a single verdict. If software side says `gap_confirmed` but hardware side says `exists_mature`, the verdict is `exists_weak` (the integrated experience is the opportunity).

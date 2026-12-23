# Web cache incidents

A small simulation of a content site with three layers. The design follows Adobe Experience Manager (AEM), but it is not the real product.

```mermaid
flowchart LR
  A[Author :4502<br/>editors change pages] --> Q[Replication queue]
  Q --> P[Publish :4503]
  P --> D[Dispatcher :8080<br/>cache and filters]
  D --> U[Users]
  Q -. flush .-> D
```

## Start

```bash
cd web-cache-incidents
python cms_lab.py --scenario 1
```

Leave it running and use a second terminal. The user and password are `admin` / `admin`, only for this lab. On Windows PowerShell write `curl.exe` instead of `curl`.

| Scenario | Ticket |
|---|---|
| 0 | Healthy environment, to explore |
| 1 | P2: stale content on the home page |
| 2 | P2: published changes never go live |
| 3 | P3: 404 on a JSON endpoint used by the mobile app |
| 4 | P1: error 500 on the product page |
| 5 | P3: a page is always slow |
| 6 | Surprise: one of the five, at random |

## Useful commands

```bash
# Same page in each layer
curl http://localhost:8080/content/demo/us/en/home.html
curl http://localhost:4503/content/demo/us/en/home.html
curl -u admin:admin http://localhost:4502/content/demo/us/en/home.json

# Cache headers: X-Cache HIT or MISS, Age
curl -I http://localhost:8080/content/demo/us/en/home.html

# Edit and publish
curl -u admin:admin -X POST "http://localhost:4502/edit?path=/content/demo/us/en/home&title=New%20title"
curl -u admin:admin -X POST "http://localhost:4502/bin/replicate?path=/content/demo/us/en/home"

# Queue and flush agent
curl -u admin:admin http://localhost:4502/bin/queue
curl -u admin:admin -X POST "http://localhost:4502/bin/queue/remove?id=N"
curl -u admin:admin http://localhost:4502/bin/flushagent
curl -u admin:admin -X POST "http://localhost:4502/bin/flushagent?port=NNNN"

# Clear the cache of one page
curl -X POST -H "CQ-Action: Activate" -H "CQ-Handle: /content/demo/us/en/home" http://localhost:8080/dispatcher/invalidate.cache

# Deploy what is in config_repo.json
curl -u admin:admin -X POST http://localhost:4502/bin/cloudmanager/pipeline/start
```

The logs are in the `logs` folder.

## Solutions

<details><summary>Scenario 1: stale content</summary>

- **Evidence:** publish has the new title and the dispatcher has the old one with a high `Age`. `replication.log` shows `Connection refused (localhost:8081)`.
- **Mitigation:** clear the cache of that page.
- **Root cause:** the flush agent points to the wrong port.
- **Fix:** set it to 8080, publish again and check that the log says `invalidated`.
</details>

<details><summary>Scenario 2: nothing goes live</summary>

- **Evidence:** the queue status is `blocked`. The first item is a 2.1 GB video, over the 1 GB limit.
- **Mitigation:** remove that item. The rest of the queue is published.
- **Next step:** tell the author of the video and add an alert for a blocked queue.
</details>

<details><summary>Scenario 3: 404 only on the live site</summary>

- **Evidence:** publish answers 200 and the dispatcher 404. `dispatcher.log` shows `Filter rejects`.
- **Root cause:** there is no rule that allows `.model.json`.
- **Fix:** in `config_repo.json`, add `{"type": "allow", "glob": "/content/*.model.json"}` after the `deny *` rule, because the last rule that matches wins. Then run the pipeline.
</details>

<details><summary>Scenario 4: error 500</summary>

- **Evidence:** `error.log` has a `NullPointerException` because `price` is null, and shows who removed the field.
- **Fix:** add the price again and publish: `/edit?path=/content/demo/us/en/products/smartwatch&price=usd%2079`
- **Next step:** ask development to validate empty fields.
</details>

<details><summary>Scenario 5: slow page</summary>

- **Evidence:** the page is never cached (`Dispatcher: no-cache`) and `error.log` says `Traversed 10000 nodes`.
- **Root cause:** the query has no index.
- **Fix:** add `"teamMemberIndex"` to `oak_indexes` in `config_repo.json`, run the pipeline and measure again.
</details>

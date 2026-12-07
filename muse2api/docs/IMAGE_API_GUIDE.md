# Muse2API Image Generation Guide (For AI Agents)

This document explains how to call the **muse2api** OpenAI-compatible Image API to generate images from text, edit/remix images using reference images, request transparent backgrounds, and handle long-running generations asynchronously.

---

## 1. Connection & Authentication

- **Base URL**: `http://127.0.0.1:18610/v1` (or your deployed gateway URL)
- **Authentication**: Every `/v1/*` request requires a Bearer token:
  ```http
  Authorization: Bearer <API_KEY>
  ```
- **OpenAI SDK Compatibility**: Standard OpenAI clients (`openai` Python/Node SDK) work by setting `base_url` and `api_key`.

---

## 2. Endpoints Overview

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/images/generations` | Generate image(s) from a text prompt (and optional reference images) |
| `GET` | `/v1/images/generations/{task_id}` | Poll an async image generation task |
| `POST` | `/v1/images/edits` | Multipart form upload (`image` / `image[]` + `prompt`) using reference images |
| `GET` | `/v1/media/{name}` | Download a generated image returned as a `url` |

---

## 3. Text-to-Image & Reference-Image Generation (`POST /v1/images/generations`)

### Request Body (JSON)

| Field | Type | Default | Description |
|---|---|---|---|
| `prompt` | `string` | **Required** | Text description of the image to generate (`min_length=1`). |
| `model` | `string` | `"muse-image"` | Accepted values: `"muse-image"`, `"dall-e-3"`, `"gpt-image-1"` (all resolve to `muse-image`). |
| `n` | `integer` | `1` | Number of images (`1` to `4`). |
| `size` | `string` | `null` | Aspect ratio or size string (e.g. `"16:9"`, `"1:1"`, `"9:16"`). |
| `response_format` | `"url"` \| `"b64_json"` | `"url"` | `"url"` returns `/v1/media/...` links; `"b64_json"` returns base64-encoded image data. |
| `background` | `"auto"` \| `"opaque"` \| `"transparent"` | `null` | `"transparent"` cuts out the subject locally and returns an RGBA PNG (requires server `[matting]` extra; adds ~30s on CPU). |
| `image` | `string` \| `string[]` | `null` | Up to **4** reference images (each a `data:` URL, public `http(s)://` URL, or bare base64 string). |
| `async` | `boolean` | `false` | If `true`, returns a task object immediately instead of waiting. Always stores results as `url`. |
| `user` | `string` | `null` | Optional end-user identifier. |

### Sync Response (`"async": false`)

```json
{
  "created": 1796561344,
  "data": [
    {
      "revised_prompt": "A cute red fox sitting in a sunlit forest, digital art",
      "url": "http://127.0.0.1:18610/v1/media/img_1fa9795cf8c34272.webp"
    }
  ]
}
```

If `response_format` is `"b64_json"`, each item in `data` contains `"b64_json"` instead of `"url"`.

### Async Response (`"async": true`)

Use `"async": true` when calling through reverse proxies with strict timeouts (e.g., Cloudflare's ~100s limit) or when generating multiple/high-latency images:

```json
{
  "id": "task_0123456789abcdef",
  "object": "image.task",
  "status": "queued",
  "progress": 0,
  "created_at": 1796561344,
  "model": "muse-image",
  "result": null,
  "error": null
}
```

Poll `GET /v1/images/generations/{task_id}` until `status` is `"succeeded"` or `"failed"`. When `"succeeded"`, `result` contains `{"created": ..., "data": [{"revised_prompt": ..., "url": ...}]}`.

---

## 4. Multipart Image Edits (`POST /v1/images/edits`)

Use this endpoint when uploading local image files as `multipart/form-data` (compatible with `client.images.edit()`).

- **Image fields**: `image` or `image[]` (1 to 4 uploaded image files).
- **Form fields**: `prompt` (required), plus any fields from `/v1/images/generations` (`model`, `n`, `size`, `response_format`, `background`, `async`, `user`).
- **Important limitation**: `mask` (inpainting) is **not supported** and returns `400 InvalidRequest` if provided. Uploaded images act as visual references for generating a new image according to `prompt`.

---

## 5. Code Examples

### Python (OpenAI SDK)

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:18610/v1",
    api_key="<API_KEY>",
)

resp = client.images.generate(
    model="muse-image",
    prompt="A cute red fox sitting in a sunlit forest, digital art",
    size="16:9",
    response_format="url",
)
print(resp.data[0].url)
```

### Python (`httpx` / `requests` with Async Polling)

```python
import time
import requests

BASE = "http://127.0.0.1:18610/v1"
HEADERS = {"Authorization": "Bearer <API_KEY>"}

task = requests.post(
    f"{BASE}/images/generations",
    headers=HEADERS,
    json={
        "prompt": "Minimalist isometric coffee shop, warm lighting",
        "size": "16:9",
        "async": True,
    },
    timeout=30,
).json()

while task["status"] in ("queued", "running"):
    time.sleep(3)
    task = requests.get(
        f"{BASE}/images/generations/{task['id']}",
        headers=HEADERS,
        timeout=30,
    ).json()

if task["status"] == "succeeded":
    print("Image URL:", task["result"]["data"][0]["url"])
else:
    raise RuntimeError(task["error"])
```

### cURL Examples

**Basic text-to-image:**
```bash
curl http://127.0.0.1:18610/v1/images/generations \
  -H "Authorization: Bearer <API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"A cyberpunk street on a rainy night","size":"16:9","response_format":"url"}'
```

**With reference image (JSON):**
```bash
curl http://127.0.0.1:18610/v1/images/generations \
  -H "Authorization: Bearer <API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"The same fox wearing a red scarf, snowing","image":"https://example.com/fox.png"}'
```

**With local file upload (`/v1/images/edits`):**
```bash
curl http://127.0.0.1:18610/v1/images/edits \
  -H "Authorization: Bearer <API_KEY>" \
  -F "image[]=@fox.png" \
  -F "prompt=The same fox wearing a red scarf"
```

---

## 6. Rules & Edge Cases for AI Agents

1. **Always check HTTP status**:
   - `401`: Invalid or missing `API_KEY`.
   - `400`: Invalid parameters (e.g., `> 4` reference images, `mask` provided, empty `prompt`, or wrong `model` kind like `muse-video`).
   - `501`: Feature not implemented on the active driver (e.g., `http` driver).
   - `502` / `503` / `504`: Upstream error, no available account in pool, or generation timeout.
2. **Reference image URLs & SSRF guard**: Server-side fetching of `image` URLs rejects private, link-local, and loopback (`127.0.0.1`, `localhost`) addresses. For local files, convert to a `data:image/...;base64,...` URL or upload via `POST /v1/images/edits`.
3. **Timeouts**: Sync image generation typically takes 20–90 seconds. Use `"async": true` if your HTTP client or proxy has a short timeout.
4. **Media retention**: Files served at `/v1/media/{name}` are pruned automatically after `MUSE2API_MEDIA_RETENTION_DAYS` (default 14 days). Download and save the image if you need permanent storage.
5. **Do not pass `mask`**: Never send a `mask` field to `/v1/images/edits`; describe the desired edit in `prompt` instead.

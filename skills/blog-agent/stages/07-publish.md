---
name: publish
title: Publish — platform-ready package
output: 07-publish.md
checkpoint: true
---

Goal: package everything so the post can be published on the business's platform
(WordPress, Webflow, Ghost, Squarespace, HubSpot, Substack, etc.) without further decisions.

Output:
1. A fenced ```json block with exactly these keys:
   `title`, `slug`, `seo_title`, `meta_description`, `excerpt` (≤ 200 chars), `tags` (list),
   `category`, `featured_image_alt`, `body_markdown` (the final copy with SEO edits applied),
   `cta` ({"text", "url"}), `og_title`, `og_description`, `faq` (list of {"q","a"}).
2. A **Pre-publish checklist** (placeholders resolved, links work, images uploaded with alt
   text, CTA link tracked with UTM, preview checked on mobile, author/date set).
3. **Recommended publish date and time** with a one-line reason.

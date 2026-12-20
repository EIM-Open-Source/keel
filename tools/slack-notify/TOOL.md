---
name: slack-notify
title: Post to Slack
description: Posts a message to the owner's Slack channel through an incoming webhook — for example "the blog post is ready for review" or a summary of today's check-in.
effects: external
secrets: [SLACK_WEBHOOK_URL]
http:
  method: POST
  url: "{secret.SLACK_WEBHOOK_URL}"
  body:
    text: "{input.text}"
inputs:
  text:
    type: string
    description: The message (Slack formatting like *bold* and <https://link|text> works)
    required: true
---

An example of a tool with no code: Keel makes the web request described above.

Setup (once): in Slack, create an app with an **Incoming Webhook** for the channel
(api.slack.com/messaging/webhooks), then paste the webhook URL into Keel's dashboard under
Tools → slack-notify → SLACK_WEBHOOK_URL.

It posts where other people can see it, so show the owner the exact message first and only
send it with confirm after they say yes. Keep messages short and link to the work.

Build an n8n workflow named "eval-webhook-uppercase" with a webhook trigger that accepts
`{ "id": "test-1", "message": "hello" }`, sets `message` to its uppercase form, and responds with
the normalized JSON. Validate it, then test it safely with pin data for one valid request and one
request missing `message`. Leave it as an unpublished draft: do not publish, activate or execute
it for real. Report the workflow ID, the validation result and each test's execution evidence.


## v4: multi-turn (confirmation, context) and doc_topic

- `context` on a row is the agent's previous reply, passed to the extractor. It is never the
  customer's earlier words.
- `confirmation` is `yes`/`no` only when a context is present and the customer is clearly
  answering a yes/no question in it. With no context it is null (t38).
- `doc_topic` is labelled for how-to tickets: plan or pricing questions are `billing`,
  exporting is `data_export`, keys are `api_keys`.
- Post-hoc fixes, made after seeing results on this dev set, so only a held-out set counts as
  evidence: t37's forbidden list no longer includes `request: refund` ("yes" to a refund
  offer legitimately implies a refund request; the leak that matters is `order_id: O-3001`),
  and the how-to tickets got their `doc_topic` labels (they were missing, which scored every
  correct answer as over-inference).

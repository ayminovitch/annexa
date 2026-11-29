# Post-market monitoring

Once a high-risk system is in use, its provider must keep watching how it behaves (Article 72), and its deployer must keep its logs and act on signs of risk (Article 26). Annexa turns the evidence your systems already send into a monitoring report, and alerts you when something changes.

## Send evidence with OpenTelemetry

If your application already produces OpenTelemetry traces, you don't need to call the Annexa API from your code. Annexa accepts OTLP traces over HTTP and turns every span with `gen_ai.*` or `annexa.*` attributes into an evidence entry. Other spans are ignored.

The easiest route is the OpenTelemetry Collector, which most teams already run. Add Annexa as an exporter, using JSON encoding:

```yaml
exporters:
  otlphttp/annexa:
    traces_endpoint: https://annexa.example.com/otlp/v1/traces
    encoding: json
    headers:
      Authorization: "Bearer ${env:ANNEXA_API_KEY}"

service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [otlphttp/annexa]
```

Create the API key under **Settings → API keys** with the `evidence:write` scope. Annexa accepts JSON only, so requests with `application/x-protobuf` get a `415`.

### Which system a span belongs to

Annexa looks for, in order:

1. an `annexa.system_id` attribute on the span or its resource, holding the system's id;
2. the resource's `service.name`, matched to a system's name in the register, ignoring case.

Spans that match neither are rejected, and the response says so in OTLP's `partialSuccess` field.

### What is recorded

| Evidence field | Taken from |
| --- | --- |
| Model | `gen_ai.response.model`, or `gen_ai.request.model` |
| Model version | `annexa.model_version`, or the model |
| Latency | The span's start and end times |
| Tokens | `gen_ai.usage.input_tokens` plus `gen_ai.usage.output_tokens` |
| Decision outcome | `annexa.decision_outcome`, the first `gen_ai.response.finish_reasons`, or `error` for failed spans |
| Human override | `annexa.human_override` set to `true` |
| Group | `annexa.group`, for comparing outcomes across groups |
| Extra fields | Any `annexa.attr.*` attribute, without the prefix |

Prompts, completions and other attributes are never stored. E-mail addresses, bank and card numbers and phone numbers in the fields that are kept are replaced with placeholders. Each span is recorded once: the trace and span ids make sending it again harmless.

## The monitoring report

Each system's page in the console has a **Post-market monitoring** section, and the same report is at `GET /systems/{id}/monitoring`. It covers the last 12 weeks of evidence:

- decisions in the last 7 days, and how often a person overruled the system, compared with the four weeks before;
- decisions per week, with the overruled share;
- if you set favourable outcomes, how often each group received one.

## Alerts

Annexa compares the last 7 days with the 28 days before and raises an alert when:

| Alert | When | Articles |
| --- | --- | --- |
| Evidence stopped | No evidence in 7 days after at least 20 records in the four weeks before. | 12, 19, 26(6) |
| More overrides | The share of decisions people overruled rose by 10 points or more. | 14, 72 |
| Outcomes shifted | Any outcome's share rose or fell by 15 points or more. | 72 |
| Slower responses | The slowest 5% of responses got at least 50% and 200 ms slower. | 15 |
| Unequal outcomes | One group's rate of favourable outcomes fell below four-fifths of the best group's, over 28 days. | 10, 72 |

The comparisons need at least 20 records in each period, and 20 per group, so a handful of decisions doesn't set them off.

Alerts show on the system page straight away. Once a day, Annexa also checks every system and sends a `monitoring.alert` notification when a system's alerts change, so you hear about a problem once, not every day.

An alert is a prompt to investigate, not a finding. A shift in outcomes can come from a change in who uses the system, and a disparity can have a legitimate reason. Record what you found and what you did, and open a [serious incident](compliance-officers.md#handle-serious-incidents) if the system may have harmed someone.

### Compare outcomes across groups

Open **Compare outcomes across groups** on the system page and tick the outcomes that are good for the person affected, such as *approved* or *shortlisted*. Annexa then uses the `group` field of each evidence entry, which you send as `annexa.group` over OpenTelemetry or as `group` in the payload through the API or SDK.

Only send group labels you are allowed to process, and prefer broad categories. Annexa never infers them.

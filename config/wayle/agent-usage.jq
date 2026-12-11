# One provider from `quotabar snapshot`, as a Wayle custom module's JSON:
# session and weekly percentages and the time until the session resets.
def pct: if .expired then "?" else "\(.used_percent | round)%" end;

.providers[] | select(.id == $provider) |
if .available != true or .summary == "—" then
  {text: "--", tooltip: (.error // "No data available")}
else
  (.windows // []) as $windows |
  ($windows | map(select(.id == "primary")) | first) as $session |
  ($windows | map(select(.id == "secondary")) | first) as $week |
  (.summary | split(" ")) as $parts |
  {
    # The summary prefers Claude's Fable-only week; show the all-models
    # week like the custom bar.
    text: (if $session and $week and ($parts | length) > 1
      then [$parts[0], ($week | pct)] + $parts[2:]
      else $parts end | join(" ")),
    tooltip: ([if .stale then "\(.name): stale" else empty end]
      + ($windows | map("\(.title): \(pct) · \(.reset_text)")) | join("\n")),
    class: .severity
  }
end

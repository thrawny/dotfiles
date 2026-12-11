# `keepawake status` as a Wayle custom module's JSON: the coffee cup is lit
# while anything keeps the machine awake.
(.active == true and .paused != true) as $awake |
{
  alt: (if $awake then "on" else "off" end),
  text: "",
  class: (if $awake then "awake" else "asleep" end),
  tooltip: ([
    if (.error // "") != "" then "Error: \(.error)"
    elif .paused then "Keep awake: paused"
    else "Keep awake: \(if $awake then "on" else "off" end)" end
  ] + ((.reasons // []) | map("Because: \(.)"))
    + ((.rules // []) | map("\(.name): \(if .active then "active" else "waiting" end)"))
  | join("\n"))
}

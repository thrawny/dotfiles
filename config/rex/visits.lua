-- Run by init.lua as `rex do --all`, because init.lua itself gets no events.
-- Every tab that becomes its session's active window counts as visited.
rex.on("active_window_changed", function(ctx, ev)
  if ev.window_id then
    rex.invoke("agent_visit_window", { session_id = ctx.session_id, window_id = ev.window_id })
  end
end)

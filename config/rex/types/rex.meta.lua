---@meta
-- LuaLS types for the Rex Lua API, written by hand from
-- https://www.superlogical.com/rex/docs/reference/lua. Rex ships no stubs.
-- Server results stay plain tables: `rex api describe <method>` documents them.

---@class Rex.Context
---@field session_id? string
---@field block_id? string
---@field client_id? string
---@field origin? string
---@field server? string

---@class Rex.KeyEvent
---@field keybinding string
---@field prefix? string[]

---@class Rex.ActionSpec
---@field name string Lowercase letters, digits and underscores.
---@field title string Shown in the command palette.
---@field run fun(ctx: Rex.Context, args: table?): any
---@field description? string
---@field category? string
---@field keywords? string
---@field args? table<string, string>|table Argument types, or a JSON Schema.
---@field repeats? boolean

---@class Rex.Binding
---@field key string
---@field mode? string
---@field action? string
---@field fn? function
---@field args? table
---@field source string

---@class Rex.UiItem
---@field id string
---@field title? string
---@field subtitle? string
---@field icon? string
---@field detail? string
---@field selected? boolean

---@class Rex.UiInputOptions
---@field title string
---@field placeholder? string
---@field value? string
---@field confirm? string
---@field timeout? number

---@class Rex.UiPickOptions: Rex.UiInputOptions
---@field items (Rex.UiItem|string)[]
---@field multiple? boolean
---@field allow_other? boolean

---@class Rex.HostSpec
---@field label string
---@field endpoints? string[]
---@field endpoint? string
---@field id? string
---@field icon? string

---@class Rex.ExecOptions
---@field cwd? string
---@field env? table<string, string|false>
---@field clear_env? boolean
---@field stdin? string|boolean
---@field timeout? number
---@field stdout? false|fun(chunk: string)
---@field stderr? false|fun(chunk: string)
---@field text? boolean
---@field detach? boolean

---@class Rex.ExecResult
---@field code integer
---@field signal? string
---@field stdout string
---@field stderr string
---@field timed_out? boolean
---@field ok boolean

---@class Rex.ExecHandle
---@field pid integer
local ExecHandle = {}
---@param seconds? number
---@return Rex.ExecResult?, string?
function ExecHandle:wait(seconds) end
---@param data string
---@return true?, string?
function ExecHandle:write(data) end
function ExecHandle:close_stdin() end
---@param signal? string|integer
function ExecHandle:kill(signal) end
---@return boolean
function ExecHandle:running() end

---@class Rex.SessionExecOptions
---@field cwd? string
---@field block? string|Rex.Block
---@field env? table<string, string|false>
---@field interactive? boolean
---@field timeout? number
---@field max_bytes? integer

---@class Rex.SessionExecResult
---@field code integer
---@field output string
---@field timed_out? boolean
---@field truncated? boolean
---@field ok boolean

---@class Rex.Timer
local Timer = {}
function Timer:cancel() end
---@return boolean
function Timer:active() end

---@class Rex.Block
---@field id string
---@field session_id string
---@field [string] fun(self: Rex.Block, args?: table): table?, string?
local Block = {}
---@param args? table
---@return table?, string?
function Block:close(args) end
---@param ev table
---@return boolean
function Block:event(ev) end
---@param name string
---@param args? table
---@return table?, string?
function Block:call(name, args) end

---@class Rex.Layout

---@class Rex.TerminalOptions
---@field command? string[]
---@field shell? string
---@field cwd? string
---@field initial_input? string
---@field exit? { on_completion: boolean }

---@class Rex.LayoutBlockSpec
---@field flavor string
---@field options? Rex.TerminalOptions|table

---@alias Rex.Method fun(args?: table): table?, string?

-- Session methods. `session_id` is filled in when left out. Each returns a
-- result table, or nil and an error message.
---@class Rex.SessionApi
---@field view Rex.Method
---@field list_blocks Rex.Method
---@field list_clients Rex.Method
---@field describe_block Rex.Method
---@field new_window Rex.Method
---@field new_split Rex.Method
---@field new_block Rex.Method
---@field new_layer Rex.Method
---@field close_window Rex.Method
---@field close_layer Rex.Method
---@field move_block Rex.Method
---@field swap_blocks Rex.Method
---@field detach_block Rex.Method
---@field float_block Rex.Method
---@field zoom_block Rex.Method
---@field resize_pane Rex.Method
---@field resize_layer Rex.Method
---@field set_layer_state Rex.Method
---@field raise_layer Rex.Method
---@field lower_layer Rex.Method
---@field move_window Rex.Method
---@field focus_block Rex.Method
---@field focus_window Rex.Method
---@field focus_direction Rex.Method
---@field focus_next_pane Rex.Method
---@field focus_previous_pane Rex.Method
---@field focus_next_window Rex.Method
---@field focus_previous_window Rex.Method
---@field set_label Rex.Method
---@field set_window_label Rex.Method
---@field set_block_label Rex.Method
---@field own_block Rex.Method
---@field disown_block Rex.Method
---@field attach Rex.Method
---@field detach Rex.Method
---@field help Rex.Method

-- Client methods. `client_id` is filled in from ctx.client_id when left out.
---@class Rex.ClientApi
---@field action Rex.Method
---@field inspect Rex.Method
---@field key Rex.Method
---@field keymap Rex.Method
---@field list Rex.Method
---@field perform Rex.Method
---@field reply Rex.Method
---@field set_label Rex.Method
---@field set_script Rex.Method
local ClientApi = {}
-- Ask the client to perform one of its own actions after the action returns.
---@param name string
---@param args? table
function ClientApi.queue(name, args) end

---@class Rex.ServerApi
---@field session Rex.SessionApi
---@field block Rex.BlockApi
---@field call fun(method: string, args?: table): table?, string?

---@class Rex.BlockApi
---@overload fun(target?: string, creator?: string): Rex.Block?, string?
local BlockApi = {}
-- Call a method on a block. `block_id` is filled in from the current block.
---@param creator string
---@param method string
---@param args? table
---@return table?, string?
function BlockApi.call(creator, method, args) end

---@class Rex.ExecApi
---@overload fun(argv: string[], opts?: Rex.ExecOptions): Rex.ExecResult?, string?
local ExecApi = {}
---@param argv string[]
---@param opts? Rex.ExecOptions
---@return Rex.ExecHandle?, string?
function ExecApi.start(argv, opts) end
---@param argv string[]
---@param opts? Rex.SessionExecOptions
---@return Rex.SessionExecResult?, string?
function ExecApi.session(argv, opts) end

---@class Rex.Matcher
---@overload fun(opts?: { prefix?: string }): Rex.Matcher

---@class Rex
---@field args table Script only.
---@field session_id? string Script only.
---@field block_id? string Script only.
---@field client_id? string Script only.
rex = {}

-- Typed assignments instead of @field. lua_ls drops a @field's type after a
-- top-level `if` block that uses it, and then misses typos.
---@type Rex.SessionApi
rex.session = nil
---@type Rex.ClientApi
rex.client = nil
---@type Rex.BlockApi
rex.block = nil
---@type Rex.ExecApi
rex.exec = nil
---@type Rex.UiApi
rex.ui = nil
---@type Rex.LayoutApi
rex.layout = nil
---@type Rex.MatchApi
rex.match = nil
---@type Rex.JsonApi
rex.json = nil

---@param key string
---@param action string|fun(ctx: Rex.Context, ev: Rex.KeyEvent): boolean?
---@param args? table
function rex.bind(key, action, args) end

---@param key string|{ mode: string }|Rex.Binding
---@param target? string|function
---@return integer
function rex.unbind(key, target) end

---@param name string
---@param options? { exclusive?: boolean }
function rex.mode(name, options) end

---@param filter? { key?: string, mode?: string, action?: string }
---@return Rex.Binding[]
function rex.bindings(filter) end

---@return { name: string, exclusive: boolean, source: string }[]
function rex.modes() end

---@param spec Rex.ActionSpec
function rex.action(spec) end

---@param name string
---@param args? table
---@return any, string?
function rex.invoke(name, args) end

---@class Rex.UiApi
local UiApi = {}

---@param opts Rex.UiInputOptions
---@return string?, string?, string?
function UiApi.input(opts) end

-- Returns the chosen id, a list of ids with `multiple`, or `{ text = ... }`
-- for typed text with `allow_other`.
---@param opts Rex.UiPickOptions
---@return string|string[]|{ text: string }|nil, string?, string?
function UiApi.pick(opts) end

---@param method string
---@param args? table
---@return table?, string?
function rex.call(method, args) end

---@class Rex.LayoutApi
local LayoutApi = {}

---@param spec Rex.LayoutBlockSpec
---@return Rex.Layout
function LayoutApi.block(spec) end

---@param ratio number
---@param a Rex.Layout
---@param b Rex.Layout
---@return Rex.Layout
function LayoutApi.horizontal(ratio, a, b) end

---@param ratio number
---@param a Rex.Layout
---@param b Rex.Layout
---@return Rex.Layout
function LayoutApi.vertical(ratio, a, b) end

---@param event string
---@param fn fun(ctx: Rex.Context, ev: table)
function rex.on(event, fn) end

---@param event string
---@param filter? table|fun(ev: table, ctx: Rex.Context): boolean
---@param timeout? number
---@return table?, Rex.Context|string
function rex.wait(event, filter, timeout) end

---@param seconds number
function rex.sleep(seconds) end

---@param code? integer
function rex.stop(code) end

---@param spec Rex.HostSpec
function rex.host(spec) end

---@return string[]
function rex.servers() end

---@param label string
---@return Rex.ServerApi
function rex.server(label) end

---@param key string
---@param value boolean|number|string|table
function rex.set(key, value) end

---@class Rex.MatchApi
---@field uuid Rex.Matcher
---@field id Rex.Matcher
---@field name Rex.Matcher
---@field any Rex.Matcher
local MatchApi = {}
---@param dir string
---@return Rex.Matcher
function MatchApi.under(dir) end

---@param seconds number
---@param fn fun(ctx: Rex.Context)
---@return Rex.Timer
function rex.after(seconds, fn) end

---@param seconds number
---@param fn fun(ctx: Rex.Context)
---@return Rex.Timer
function rex.every(seconds, fn) end

---@class Rex.JsonApi
local JsonApi = {}

---@param value any
---@param opts? { indent?: boolean }
---@return string?, string?
function JsonApi.encode(value, opts) end

---@param text string
---@return any, string?
function JsonApi.decode(text) end

---@param level_or_message string
---@param message? string
function rex.log(level_or_message, message) end

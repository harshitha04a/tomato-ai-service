# Gateway Playground: simple chat + tool execution

This update changes the Playground's normal input from `Messages JSON` to a plain **Your message** field. The frontend constructs the OpenAI-compatible `messages` array internally. Optional system instructions, tool definitions, response format, chaos testing, and extra request fields remain under **Show advanced request options**.

## Tool execution demo

1. Choose a local Ollama model.
2. Enable **Tool execution demo**.
3. Open **Advanced request options** and click **Load get_weather demo tool**.
4. Keep streaming disabled (automatic tool execution currently uses non-streaming requests).
5. Send a request asking for weather in Hyderabad and Bangalore.
6. The UI sends the tool schema to `/v1/chat/completions`, receives tool calls, executes each supported `get_weather` call in the browser, sends `assistant` + `tool` messages back through the gateway, and displays the final model answer and each tool result.

**Data honesty:** `get_weather` is a local, deterministic demo fixture for Hyderabad and Bangalore. It is explicitly labelled as simulated and is not live weather. Other tool names are reported as unsupported until a corresponding executor is registered. The backend gateway remains OpenAI-compatible and is not modified by this frontend update.

## Apply

Extract the overlay ZIP into the repository root and allow it to overwrite:

`tomato-ai-admin-frontend/src/App.tsx`

No backend files, environment variables, database, or containers are changed.

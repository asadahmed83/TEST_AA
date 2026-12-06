// Runs the Browser AI model off the main thread so the page stays responsive.
// Keep the version in step with WEBLLM_VERSION in browser-ai.js.
import { WebWorkerMLCEngineHandler } from "https://cdn.jsdelivr.net/npm/@mlc-ai/web-llm@0.2.89/lib/index.js";

const handler = new WebWorkerMLCEngineHandler();
self.onmessage = (msg) => handler.onmessage(msg);

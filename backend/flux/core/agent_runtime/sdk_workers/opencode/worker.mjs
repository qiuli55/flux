import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { OpenCode } from '@opencode/sdk';
import { Plugin } from '@opencode/plugin';
import { Model } from '@opencode/schema/model';
import { Provider } from '@opencode/schema/provider';

const PROVIDER_ID = 'flux-selected';
const GO_URL = 'https://opencode.ai/inference/go/openai/v1';
const CHAT = '@opencode/ai/providers/openai-compatible';
const RESPONSES = '@opencode/ai/providers/openai-compatible/responses';
const ANTHROPIC = '@opencode/ai/providers/anthropic-compatible';
const PERMISSIONS = [{ action: '*', resource: '*', effect: 'deny' }];

class WorkerError extends Error {}

function selectRoute({ channel, model }) {
  if (!channel) {
    const key = process.env.FLUX_OPENCODE_GO_API_KEY?.trim();
    const allowedModel = process.env.FLUX_OPENCODE_GO_MODEL?.trim();
    if (!key || !allowedModel || (model && model !== allowedModel)) {
      throw new WorkerError('OpenCode SDK 需要配置 Go 订阅密钥和模型，或选用 Flux 密钥库模型');
    }
    return { key, model: allowedModel, endpoint: 'chat/completions', baseURL: GO_URL, runtime: CHAT, go: true };
  }
  const base = URL.parse(channel.base_url);
  if (!base || !['https:', 'http:'].includes(base.protocol) || base.username || base.password || base.search || base.hash || !channel.api_key || !model) {
    throw new WorkerError('OpenCode SDK 密钥库渠道缺少有效的地址、模型或密钥');
  }
  const route = { key: channel.api_key, model, baseURL: base.href.replace(/\/+$/, ''), go: false };
  if (channel.provider === 'anthropic' && !channel.wire_api) {
    return { ...route, endpoint: 'messages', runtime: ANTHROPIC };
  }
  if (['openai', 'openai_compatible', 'deepseek'].includes(channel.provider)) {
    if (channel.wire_api === 'responses') return { ...route, endpoint: 'responses', runtime: RESPONSES };
    if (!channel.wire_api || channel.wire_api === 'chat') return { ...route, endpoint: 'chat/completions', runtime: CHAT };
  }
  throw new WorkerError('OpenCode SDK 暂不支持该密钥库协议');
}

async function run(request, emit) {
  if (request.permission_mode !== 'plan') throw new WorkerError('OpenCode SDK 目前只支持只读计划');
  const route = selectRoute(request);
  const directory = process.cwd();
  let sessionID = request.session_id;
  const allowedURL = new URL(`${route.baseURL}/${route.endpoint}`).href;
  const scopedFetch = async (input, init) => {
    const outgoing = new Request(input, init);
    if (outgoing.url !== allowedURL || outgoing.method !== 'POST' || !sessionID) {
      return new Response(null, { status: 404 });
    }
    if (route.go) outgoing.headers.set('x-opencode-session', sessionID);
    return fetch(outgoing, { redirect: 'error' });
  };
  const selection = Plugin.define({
    id: 'flux-model-channel',
    async setup(ctx) {
      await ctx.provider.transform(providers => {
        providers.add({
          info: {
            ...Provider.Info.empty(PROVIDER_ID),
            activation: 'enabled',
            package: route.runtime,
            settings: { baseURL: route.baseURL, apiKey: route.key },
          },
          models: [{
            ...Model.Info.default(PROVIDER_ID, route.model),
            capabilities: { tools: false, input: ['text'], output: ['text'] },
          }],
        });
      });
    },
  });
  const sdk = await OpenCode.create({
    plugins: [selection],
    fetch: scopedFetch,
    config: { project: false, claude: false },
    instructions: { claude: false },
    models: { fetch: false },
    fs: { filewatcher: false, fff: false },
    database: { path: join(directory, 'opencode.sqlite3') },
  });
  const controller = new AbortController();
  try {
    const session = sessionID
      ? await sdk.sessions.get({ sessionID })
      : await sdk.sessions.create({
        location: { directory },
        agent: 'plan',
        model: { providerID: PROVIDER_ID, id: route.model },
        title: 'Flux',
        permissions: PERMISSIONS,
      });
    sessionID = session.id;
    const types = [
      'session.text.delta', 'session.reasoning.delta', 'session.execution.succeeded',
      'session.execution.failed', 'session.execution.interrupted',
    ];
    const events = sdk.events.subscribe({ types }, { signal: controller.signal })[Symbol.asyncIterator]();
    const connected = await events.next();
    if (connected.done || connected.value.type !== 'server.connected') throw new Error('OpenCode SDK 事件流未就绪');
    await sdk.sessions.prompt({ sessionID, text: request.instruction });
    const text = [];
    for await (const event of { [Symbol.asyncIterator]: () => events }) {
      if (event.data?.sessionID !== sessionID) continue;
      if (event.type === 'session.text.delta') {
        text.push(event.data.delta);
        emit('message', { delta: event.data.delta });
      } else if (event.type === 'session.reasoning.delta') {
        emit('thinking', { delta: event.data.delta });
      } else if (event.type === 'session.execution.succeeded' && text.join('').trim()) {
        return { session_id: sessionID, text: text.join('') };
      } else {
        break;
      }
    }
    throw new Error('OpenCode SDK 本轮未收到完整结果');
  } finally {
    controller.abort();
    await sdk.close();
  }
}

function emit(type, data) {
  process.stdout.write(`${JSON.stringify({ type, data })}\n`);
}

try {
  const request = JSON.parse(readFileSync(0, 'utf8'));
  const result = await run(request, emit);
  emit('result', result);
} catch (error) {
  const message = error instanceof WorkerError ? error.message : 'OpenCode SDK 本轮未完成，请核对订阅、模型与 API 通道后重试';
  emit('error', { message });
  process.exitCode = 1;
}

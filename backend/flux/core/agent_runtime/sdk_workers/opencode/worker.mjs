import { createInterface } from 'node:readline';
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
const PLAN_PERMISSIONS = [
  { action: 'bash', resource: '*', effect: 'deny' },
  { action: 'edit', resource: '*', effect: 'deny' },
  { action: 'write', resource: '*', effect: 'deny' },
];
const SUPPORTED_MODES = new Set(['plan', 'normal', 'full', 'unattended']);

class WorkerError extends Error {}

function parseHttpUrl(raw) {
  const value = String(raw || '').trim();
  if (!value) return null;
  const parsed = URL.parse(value);
  if (
    !parsed ||
    !['https:', 'http:'].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash
  ) {
    return null;
  }
  return parsed.href.replace(/\/+$/, '');
}

export function selectRoute({ channel, model }) {
  if (!channel) {
    const key = process.env.FLUX_OPENCODE_GO_API_KEY?.trim();
    const allowedModel = process.env.FLUX_OPENCODE_GO_MODEL?.trim();
    if (!key || !allowedModel || (model && model !== allowedModel)) {
      throw new WorkerError('OpenCode SDK 需要配置 Go 订阅密钥和模型，或选用 Flux 密钥库模型');
    }
    return {
      key,
      model: allowedModel,
      endpoint: 'chat/completions',
      baseURL: GO_URL,
      runtime: CHAT,
      go: true,
    };
  }
  const openaiUrl = parseHttpUrl(channel.base_url);
  const acUrl = parseHttpUrl(channel.anthropic_base_url);
  if (!channel.api_key || !model) {
    throw new WorkerError('OpenCode SDK 密钥库渠道缺少有效的模型或密钥');
  }
  const useAc =
    (channel.provider === 'anthropic' && !openaiUrl) ||
    (!openaiUrl && Boolean(acUrl));
  if (useAc) {
    const baseURL = acUrl || openaiUrl;
    if (!baseURL) {
      throw new WorkerError('OpenCode SDK 缺少有效的 AC 格式端点地址');
    }
    return {
      key: channel.api_key,
      model,
      baseURL,
      endpoint: 'messages',
      runtime: ANTHROPIC,
      go: false,
    };
  }
  if (!openaiUrl) {
    throw new WorkerError('OpenCode SDK 密钥库渠道缺少有效的端点地址');
  }
  const route = { key: channel.api_key, model, baseURL: openaiUrl, go: false };
  if (channel.provider === 'anthropic' && !channel.wire_api) {
    return { ...route, endpoint: 'messages', runtime: ANTHROPIC };
  }
  if (['openai', 'openai_compatible', 'deepseek'].includes(channel.provider)) {
    if (channel.wire_api === 'responses') {
      return { ...route, endpoint: 'responses', runtime: RESPONSES };
    }
    if (!channel.wire_api || channel.wire_api === 'chat') {
      return { ...route, endpoint: 'chat/completions', runtime: CHAT };
    }
  }
  throw new WorkerError('OpenCode SDK 暂不支持该密钥库协议');
}

function buildMcpServers(mcp) {
  const servers = {};
  if (mcp?.flux?.url) {
    servers.flux = {
      type: 'remote',
      url: mcp.flux.url,
      headers: mcp.flux.headers || {},
    };
  }
  if (mcp?.custom && typeof mcp.custom === 'object') {
    for (const [name, spec] of Object.entries(mcp.custom)) {
      if (spec && typeof spec === 'object' && spec.url) {
        servers[name] = {
          type: 'remote',
          url: spec.url,
          headers: spec.headers || {},
        };
      }
    }
  }
  return servers;
}

function allowedOrigins(route, mcpServers) {
  const prefixes = [`${route.baseURL}/${route.endpoint}`];
  for (const spec of Object.values(mcpServers)) {
    if (spec?.url) prefixes.push(String(spec.url).replace(/\/+$/, ''));
  }
  return prefixes;
}

function emit(type, data) {
  process.stdout.write(`${JSON.stringify({ type, data })}\n`);
}

async function run(request, cancelSignal) {
  const mode = String(request.permission_mode || 'normal').trim().toLowerCase();
  if (!SUPPORTED_MODES.has(mode)) {
    throw new WorkerError(`OpenCode SDK 不支持的权限模式：${mode}`);
  }
  const route = selectRoute(request);
  const stateDir = String(request.state_dir || process.cwd());
  const workDir = mode === 'plan' ? stateDir : String(request.cwd || stateDir);
  let sessionID = request.session_id || '';
  const mcpServers = buildMcpServers(request.mcp);
  const allowed = allowedOrigins(route, mcpServers);

  const scopedFetch = async (input, init) => {
    const outgoing = new Request(input, init);
    const ok = allowed.some((prefix) => outgoing.url === prefix || outgoing.url.startsWith(`${prefix}/`) || outgoing.url.startsWith(`${prefix}?`));
    if (!ok) {
      return new Response(null, { status: 404 });
    }
    if (route.go && outgoing.url.startsWith(route.baseURL) && sessionID) {
      outgoing.headers.set('x-opencode-session', sessionID);
    }
    return fetch(outgoing, { redirect: 'error' });
  };

  const modelOptions = {};
  const thinking = String(request.thinking_level || '').trim().toLowerCase();
  if (['low', 'medium', 'high'].includes(thinking)) {
    modelOptions.reasoningEffort = thinking;
  }

  const selection = Plugin.define({
    id: 'flux-model-channel',
    async setup(ctx) {
      await ctx.provider.transform((providers) => {
        providers.add({
          info: {
            ...Provider.Info.empty(PROVIDER_ID),
            activation: 'enabled',
            package: route.runtime,
            settings: { baseURL: route.baseURL, apiKey: route.key },
          },
          models: [
            {
              ...Model.Info.default(PROVIDER_ID, route.model),
              capabilities: { tools: true, input: ['text'], output: ['text'] },
              ...(Object.keys(modelOptions).length ? { options: modelOptions } : {}),
            },
          ],
        });
      });
    },
  });

  const sdk = await OpenCode.create({
    plugins: [selection],
    fetch: scopedFetch,
    config: {
      project: mode !== 'plan',
      claude: false,
      ...(Object.keys(mcpServers).length ? { mcp: mcpServers } : {}),
    },
    instructions: { claude: false },
    models: { fetch: false },
    fs: { filewatcher: false, fff: false },
    database: { path: join(stateDir, 'opencode.sqlite3') },
  });

  const controller = new AbortController();
  const onCancel = () => controller.abort();
  cancelSignal.addEventListener('abort', onCancel, { once: true });

  try {
    const permissions = mode === 'plan' ? PLAN_PERMISSIONS : [];
    const session = sessionID
      ? await sdk.sessions.get({ sessionID })
      : await sdk.sessions.create({
          location: { directory: workDir },
          agent: mode === 'plan' ? 'plan' : 'build',
          model: { providerID: PROVIDER_ID, id: route.model },
          title: 'Flux',
          permissions,
        });
    sessionID = session.id;
    const types = [
      'session.text.delta',
      'session.reasoning.delta',
      'session.tool.started',
      'session.tool.completed',
      'session.execution.succeeded',
      'session.execution.failed',
      'session.execution.interrupted',
    ];
    const events = sdk.events
      .subscribe({ types }, { signal: controller.signal })[Symbol.asyncIterator]();
    const connected = await events.next();
    if (connected.done || connected.value.type !== 'server.connected') {
      throw new Error('OpenCode SDK 事件流未就绪');
    }
    await sdk.sessions.prompt({ sessionID, text: request.instruction });
    const text = [];
    for await (const event of { [Symbol.asyncIterator]: () => events }) {
      if (event.data?.sessionID !== sessionID) continue;
      if (event.type === 'session.text.delta') {
        text.push(event.data.delta);
        emit('message', { delta: event.data.delta });
      } else if (event.type === 'session.reasoning.delta') {
        emit('thinking', { delta: event.data.delta });
      } else if (event.type === 'session.tool.started') {
        emit('tool_call', {
          call_id: String(event.data.callID || event.data.id || ''),
          name: String(event.data.tool || event.data.name || 'tool'),
          input: JSON.stringify(event.data.input ?? '').slice(0, 600),
        });
      } else if (event.type === 'session.tool.completed') {
        emit('tool_result', {
          call_id: String(event.data.callID || event.data.id || ''),
          name: String(event.data.tool || event.data.name || 'tool'),
          output: String(event.data.output ?? '').slice(0, 2000),
          is_error: Boolean(event.data.error),
        });
      } else if (event.type === 'session.execution.succeeded') {
        const usage = event.data?.usage;
        if (usage && typeof usage === 'object') {
          emit('usage', {
            input_tokens: Number(usage.inputTokens || usage.input_tokens || 0),
            output_tokens: Number(usage.outputTokens || usage.output_tokens || 0),
            cache_read_tokens: Number(usage.cacheReadTokens || usage.cache_read_tokens || 0),
          });
        }
        return { session_id: sessionID, text: text.join('') };
      } else {
        break;
      }
    }
    throw new Error('OpenCode SDK 本轮未收到完整结果');
  } finally {
    cancelSignal.removeEventListener('abort', onCancel);
    controller.abort();
    await sdk.close();
  }
}

async function main() {
  const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
  const cancelController = new AbortController();
  let started = false;
  let runPromise = null;

  for await (const line of rl) {
    if (!line.trim()) continue;
    let parsed;
    try {
      parsed = JSON.parse(line);
    } catch {
      continue;
    }
    if (!started) {
      started = true;
      const request = parsed?.type === 'start' && parsed.data ? parsed.data : parsed;
      runPromise = run(request, cancelController.signal)
        .then((result) => {
          emit('result', result);
          rl.close();
        })
        .catch((error) => {
          const message =
            error instanceof WorkerError
              ? error.message
              : 'OpenCode SDK 本轮未完成，请核对订阅、模型与 API 通道后重试';
          emit('error', { message });
          process.exitCode = 1;
          rl.close();
        });
      continue;
    }
    if (parsed?.type === 'cancel') {
      cancelController.abort();
    }
  }
  if (runPromise) {
    await runPromise;
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  await main();
}

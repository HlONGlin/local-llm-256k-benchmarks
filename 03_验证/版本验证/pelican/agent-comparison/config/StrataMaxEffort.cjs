const http = require('node:http');
const fs = require('node:fs');
const { pipeline } = require('node:stream');

const [readyPath, auditPath] = process.argv.slice(2);
const audit = (entry) => fs.appendFileSync(auditPath, JSON.stringify({
  at: new Date().toISOString(), ...entry
}) + '\n');
let requestId = 0;

const server = http.createServer(async (req, res) => {
  const chunks = [];
  try {
    for await (const chunk of req) chunks.push(chunk);
    let data = Buffer.concat(chunks);
    const path = req.url.split('?')[0];
    const anthropic = path === '/v1/messages';
    const id = ++requestId;
    if (req.method === 'POST' && (anthropic || path === '/v1/chat/completions')) {
      const body = JSON.parse(data);
      const original = {
        effort: body.reasoning_effort ?? body.output_config?.effort,
        thinking: body.thinking ?? body.chat_template_kwargs?.enable_thinking,
        max_tokens: body.max_tokens ?? body.max_completion_tokens,
      };
      body.reasoning_effort = 'xhigh';
      if (anthropic) {
        body.thinking = { type: 'enabled', budget_tokens: 0 };
      } else {
        body.thinking_budget = 0;
        body.chat_template_kwargs = { ...body.chat_template_kwargs, enable_thinking: true, thinking_budget: 0 };
      }
      delete body.max_tokens;
      delete body.max_completion_tokens;
      data = Buffer.from(JSON.stringify(body));
      audit({
        id, event: 'request', path, model: body.model, original,
        sent: { effort: body.reasoning_effort, thinking: true, thinking_budget: 0, max_tokens: null },
        messages: body.messages?.length, roles: body.messages?.map((message) => message.role),
        tools: body.tools?.length ?? 0,
      });
    }
    const headers = { ...req.headers, host: '127.0.0.1:8080' };
    delete headers['transfer-encoding'];
    headers['content-length'] = data.length;
    const upstream = http.request({
      hostname: '127.0.0.1', port: 8080, path: req.url, method: req.method, headers
    }, (reply) => {
      res.writeHead(reply.statusCode, reply.headers);
      let pending = '';
      let finish;
      let usage = {};
      let thinking = false;
      const streamed = reply.headers['content-type']?.includes('text/event-stream');
      if (streamed) {
        reply.setEncoding('utf8');
        reply.on('data', (chunk) => {
          const lines = (pending + chunk).split('\n');
          pending = lines.pop();
          for (const line of lines) {
            if (!line.startsWith('data: ') || line === 'data: [DONE]') continue;
            try {
              const event = JSON.parse(line.slice(6));
              const choice = event.choices?.[0];
              finish = choice?.finish_reason ?? event.delta?.stop_reason ?? finish;
              usage = { ...usage, ...event.message?.usage, ...event.usage };
              thinking ||= !!choice?.delta?.reasoning_content || event.delta?.type === 'thinking_delta';
            } catch {}
          }
        });
      }
      reply.once('end', () => audit({ id, event: 'response', status: reply.statusCode, thinking, finish, usage }));
      pipeline(reply, res, (error) => {
        if (error) audit({ id, event: 'stream_error', code: error.code });
      });
    });
    upstream.on('error', (error) => {
      audit({ id, event: 'upstream_error', code: error.code });
      if (!res.headersSent) res.writeHead(502);
      res.end();
    });
    res.on('close', () => {
      if (!res.writableEnded) upstream.destroy();
    });
    upstream.end(data);
  } catch {
    if (!res.headersSent) res.writeHead(400);
    res.end();
  }
});

server.listen(0, '127.0.0.1', () => fs.writeFileSync(readyPath, String(server.address().port)));

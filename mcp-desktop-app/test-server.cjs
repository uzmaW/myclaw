#!/usr/bin/env node

const http = require('http');

const server = http.createServer((req, res) => {
  if (req.method === 'POST' && (req.url === '/mcp' || req.url === '/mcp/secure')) {
    if (req.url === '/mcp/secure' && req.headers.authorization !== 'Bearer demo-token') {
      res.writeHead(401, { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' });
      res.end(JSON.stringify({
        jsonrpc: '2.0',
        id: null,
        error: { code: -32001, message: 'A valid bearer token is required' }
      }));
      return;
    }

    let body = '';
    req.on('data', chunk => body += chunk);
    req.on('end', () => {
      try {
        const request = JSON.parse(body);
        let result;

        switch (request.method) {
          case 'initialize':
            result = {
              protocolVersion: '2026-07-28',
              serverInfo: { name: 'Test MCP Server', version: '1.0.0' },
              capabilities: { tools: {}, resources: {}, prompts: {} }
            };
            break;

          case 'tools/list':
            result = {
              tools: [
                {
                  name: 'echo',
                  description: 'Echo back the input',
                  inputSchema: {
                    type: 'object',
                    properties: { message: { type: 'string' } },
                    required: ['message']
                  },
                  annotations: { readOnlyHint: true }
                },
                {
                  name: 'calculate',
                  description: 'Simple calculator',
                  inputSchema: {
                    type: 'object',
                    properties: {
                      operation: { type: 'string', enum: ['add', 'subtract', 'multiply', 'divide'] },
                      a: { type: 'number' },
                      b: { type: 'number' }
                    },
                    required: ['operation', 'a', 'b']
                  }
                }
              ]
            };
            break;

          case 'tools/call':
            if (request.params.name === 'echo') {
              result = {
                content: [{ type: 'text', text: `Echo: ${request.params.arguments.message}` }]
              };
            } else if (request.params.name === 'calculate') {
              const { operation, a, b } = request.params.arguments;
              let answer;
              switch (operation) {
                case 'add': answer = a + b; break;
                case 'subtract': answer = a - b; break;
                case 'multiply': answer = a * b; break;
                case 'divide': answer = a / b; break;
              }
              result = {
                content: [{ type: 'text', text: `Result: ${answer}` }]
              };
            }
            break;

          case 'resources/list':
            result = { resources: [
              { uri: 'note://test', name: 'Test Note', description: 'A test note', mimeType: 'text/plain' },
              { uri: 'skill://demo', name: 'Demo Skill', description: 'A sample skill workflow', mimeType: 'text/markdown' },
              { uri: 'ui://demo-widget', name: 'Demo Widget', description: 'A sample MCP Apps widget', mimeType: 'text/html' }
            ]};
            break;

          case 'resources/read':
            if (request.params.uri === 'note://test') {
              result = { contents: [{ uri: 'note://test', mimeType: 'text/plain', text: 'This is a reproducible MCP test note.' }] };
            } else if (request.params.uri === 'skill://demo') {
              result = { contents: [{ uri: 'skill://demo', mimeType: 'text/markdown', text: '# Demo skill\n\n1. Connect\n2. Browse\n3. Invoke' }] };
            } else if (request.params.uri === 'ui://demo-widget') {
              result = { contents: [{ uri: 'ui://demo-widget', mimeType: 'text/html', text: '<strong>Demo widget</strong>' }] };
            } else {
              result = { contents: [{ uri: request.params.uri, mimeType: 'text/plain', text: 'Resource not found' }] };
            }
            break;

          case 'prompts/list':
            result = { prompts: [
              {
                name: 'greeting',
                description: 'Generate a personalized greeting',
                arguments: [
                  { name: 'name', description: 'Name to greet', required: true }
                ]
              }
            ]};
            break;

          case 'prompts/get':
            if (request.params.name === 'greeting') {
              const name = request.params.arguments?.name || 'friend';
              result = {
                description: 'Generate a personalized greeting',
                messages: [
                  { role: 'user', content: { type: 'text', text: `Please greet ${name} warmly.` } }
                ]
              };
            }
            break;

          default:
            result = { error: 'Method not supported' };
        }

        const response = {
          jsonrpc: '2.0',
          id: request.id,
          result
        };

        res.writeHead(200, { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' });
        res.end(JSON.stringify(response));
      } catch (e) {
        res.writeHead(500);
        res.end(JSON.stringify({ error: e.message }));
      }
    });
  } else if (req.method === 'GET' && req.url === '/health') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ ok: true }));
  } else if (req.method === 'OPTIONS') {
    res.writeHead(200, {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, Authorization, MCP-Protocol-Version'
    });
    res.end();
  } else {
    res.writeHead(404);
    res.end();
  }
});

server.listen(9999, () => {
  console.log('✅ Test MCP Server running at http://localhost:9999/mcp');
  console.log('');
  console.log('Tools available:');
  console.log('  - echo (message: string)');
  console.log('  - calculate (operation: add/subtract/multiply/divide, a: number, b: number)');
  console.log('');
  console.log('Connect the MCP Desktop App to: http://localhost:9999/mcp');
});

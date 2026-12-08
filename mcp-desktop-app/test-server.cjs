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
              { uri: 'note://test', name: 'Test Note', description: 'A test note', mimeType: 'text/plain' }
            ]};
            break;

          case 'prompts/list':
            result = { prompts: [
              { name: 'greeting', description: 'Generate a greeting' }
            ]};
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

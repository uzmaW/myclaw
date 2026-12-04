import net from "node:net";

const IPV4_BLOCKS: Array<[string, number]> = [
	["0.0.0.0", 8],
	["10.0.0.0", 8],
	["100.64.0.0", 10],
	["127.0.0.0", 8],
	["169.254.0.0", 16],
	["172.16.0.0", 12],
	["192.0.0.0", 24],
	["192.0.2.0", 24],
	["192.88.99.0", 24],
	["192.168.0.0", 16],
	["192.175.48.0", 24],
	["198.18.0.0", 15],
	["198.51.100.0", 24],
	["203.0.113.0", 24],
	["224.0.0.0", 4],
	["233.252.0.0", 24],
	["240.0.0.0", 4],
];

const IPV6_BLOCKS: Array<[string, number]> = [
	["::", 128],
	["::1", 128],
	["::ffff:0:0", 96],
	["64:ff9b::", 96],
	["64:ff9b:1::", 48],
	["100::", 64],
	["2001::", 23],
	["2001:db8::", 32],
	["fc00::", 7],
	["fe80::", 10],
	["ff00::", 8],
];

const ipv4Blocklist = new net.BlockList();
const ipv6Blocklist = new net.BlockList();
for (const [network, prefix] of IPV4_BLOCKS) {
	ipv4Blocklist.addSubnet(network, prefix, "ipv4");
}
for (const [network, prefix] of IPV6_BLOCKS) {
	ipv6Blocklist.addSubnet(network, prefix, "ipv6");
}

export function isPublicRoutableIp(address: string): boolean {
	if (net.isIPv4(address)) {
		return !ipv4Blocklist.check(address, "ipv4");
	}
	if (net.isIPv6(address)) {
		return !ipv6Blocklist.check(address, "ipv6");
	}
	return false;
}

function isLocalHostname(hostname: string): boolean {
	const name = hostname.toLowerCase();
	return (
		name === "localhost" ||
		name.endsWith(".localhost") ||
		name.endsWith(".local") ||
		name.endsWith(".internal")
	);
}

/**
 * CIMD metadata fetch boundary. Literal private addresses are rejected before
 * the request; Workers fetch resolves and connects through Cloudflare's
 * outbound network, and redirects are returned rather than followed.
 */
export async function fetchClientMetadataResource(
	input: RequestInfo | URL,
	init?: RequestInit,
): Promise<Response> {
	const request = new Request(input, init);
	if (request.method !== "GET" && request.method !== "HEAD") {
		throw new Error("CIMD transport only supports GET and HEAD");
	}
	const url = new URL(request.url);
	if (url.protocol !== "https:" || url.username || url.password || url.hash) {
		throw new Error("CIMD resources must be credential-free HTTPS URLs without fragments");
	}
	if (isLocalHostname(url.hostname)) {
		throw new Error("CIMD host resolves to a special-use or invalid address");
	}
	if (net.isIP(url.hostname) && !isPublicRoutableIp(url.hostname)) {
		throw new Error("CIMD host resolves to a special-use or invalid address");
	}
	return fetch(url, {
		method: request.method,
		headers: request.headers,
		redirect: "manual",
		signal: request.signal,
	});
}

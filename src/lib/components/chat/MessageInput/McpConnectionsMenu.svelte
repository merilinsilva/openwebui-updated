<script lang="ts">
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { tools as _tools } from '$lib/stores';
	import { deleteOAuthSession } from '$lib/apis/auths';
	import { getTools } from '$lib/apis/tools';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import LinkSlash from '$lib/components/icons/LinkSlash.svelte';

	const i18n = getContext('i18n');

	// Chat-box button listing only the MCP servers (tool ids "server:mcp:<id>"), each with an
	// on/off switch for this chat. Same behaviour as their rows in the Tools menu.
	export let selectedToolIds: string[] = [];
	export let oauthRedirectHandler: Function = () => {};
	export let buttonClass = '';

	let show = false;

	$: mcpServers = ($_tools ?? []).filter((t) => `${t?.id ?? ''}`.startsWith('server:mcp:'));
	$: activeCount = mcpServers.filter(
		(t) => selectedToolIds.includes(t.id) && t.authenticated !== false
	).length;

	$: if (show && $_tools === null) {
		getTools(localStorage.token).then((res) => _tools.set(res));
	}

	const toggle = async (tool) => {
		// Not signed in yet: switching it on starts the sign-in instead.
		if (tool.authenticated === false) {
			show = false;
			oauthRedirectHandler({
				id: tool.id,
				serverId: tool.id.split(':').at(-1) ?? tool.id,
				authType: 'mcp'
			});
			return;
		}
		await tick();
		selectedToolIds = selectedToolIds.includes(tool.id)
			? selectedToolIds.filter((id) => id !== tool.id)
			: [...selectedToolIds, tool.id];
	};

	const disconnect = async (tool) => {
		try {
			await deleteOAuthSession(localStorage.token, `mcp:${tool.id.split(':').at(-1)}`);
			toast.success($i18n.t('OAuth session disconnected'));
			selectedToolIds = selectedToolIds.filter((id) => id !== tool.id);
			_tools.set(await getTools(localStorage.token));
		} catch (err) {
			toast.error(err ?? $i18n.t('Failed to disconnect'));
		}
	};
</script>

{#if mcpServers.length > 0}
	<Dropdown bind:show side="top">
		<button type="button" class={buttonClass} aria-label={$i18n.t('Connectors')}>
			<span
				class="size-1.5 shrink-0 rounded-full {activeCount > 0 ? 'bg-green-500' : 'bg-gray-300 dark:bg-gray-600'}"
				aria-hidden="true"
			></span>
			<span class="hidden @md:inline">{$i18n.t('Connectors')}</span>
			<span
				class="min-w-4 rounded-full bg-gray-100 dark:bg-gray-800 px-1 text-center text-[0.6875rem] text-gray-600 dark:text-gray-300"
				>{activeCount}/{mcpServers.length}</span
			>
		</button>

		<div slot="content">
			<DropdownMenu className="w-72 max-h-80 overflow-hidden">
				<div class="px-2 pt-1 pb-1.5 text-xs text-gray-500 dark:text-gray-400">
					{$i18n.t('Turn connections on or off for this chat.')}
				</div>
				<div class="flex max-h-64 flex-col gap-0.5 overflow-y-auto scrollbar-thin">
					{#each mcpServers as tool (tool.id)}
						{@const on = selectedToolIds.includes(tool.id) && tool.authenticated !== false}
						<button
							type="button"
							class="flex w-full items-center gap-2 h-[1.875rem] px-2 text-[0.8125rem] rounded-xl hover:bg-gray-50/40 dark:hover:bg-gray-800/40"
							aria-pressed={tool.authenticated === false ? undefined : on}
							on:click={() => toggle(tool)}
						>
							<span
								class="size-1.5 shrink-0 rounded-full {tool.authenticated === false
									? 'bg-amber-500'
									: on
										? 'bg-green-500'
										: 'bg-gray-300 dark:bg-gray-600'}"
								aria-hidden="true"
							></span>
							<Tooltip
								content={tool.meta?.description ?? ''}
								allowHTML={false}
								placement="top-start"
								className="flex min-w-0 flex-1"
							>
								<span class="truncate text-left">{tool.name}</span>
							</Tooltip>

							{#if tool.authenticated === false}
								<span class="shrink-0 text-xs text-amber-600 dark:text-amber-400"
									>{$i18n.t('Sign in')}</span
								>
							{:else}
								{#if tool.authenticated === true}
									<Tooltip content={$i18n.t('Disconnect OAuth')}>
										<span
											role="button"
											tabindex="0"
											class="shrink-0 text-gray-500 hover:text-gray-800 dark:hover:text-gray-200"
											aria-label={$i18n.t('Disconnect OAuth')}
											on:click|stopPropagation|preventDefault={() => disconnect(tool)}
											on:keydown|stopPropagation={(e) => {
												if (e.key === 'Enter' || e.key === ' ') disconnect(tool);
											}}
										>
											<LinkSlash className="size-3.5" />
										</span>
									</Tooltip>
								{/if}
								<span class="shrink-0" inert>
									<Switch state={on} />
								</span>
							{/if}
						</button>
					{/each}
				</div>
			</DropdownMenu>
		</div>
	</Dropdown>
{/if}

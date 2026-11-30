// Adapt Open WebUI's structured display items before Svelte mounts their disclosures.
// Tool calls keep their own tokens. Only the presentation is combined, never the saved message.
function earendelChatDisplay(items) {
  const thoughts = [];
  const visible = [];
  let position = 0;
  for (const item of items) {
    const tokens = item.type === 'detail_group' ? item.tokens : item.type === 'detail_single' ? [item.token] : [];
    const others = tokens.filter(token => {
      if (token.attributes.type !== 'reasoning') return true;
      if (!thoughts.length) position = visible.length;
      thoughts.push(token);
      return false;
    });
    if (others.length === tokens.length) visible.push(item);
    else if (others.length) visible.push({...item, tokens: others});
  }
  if (!thoughts.length) return items;
  const last = thoughts[thoughts.length - 1];
  const running = last.attributes.done === 'false';
  const known = thoughts.filter(token => token.attributes.duration !== '' && Number.isFinite(Number(token.attributes.duration)));
  const seconds = known.reduce((sum, token) => sum + Number(token.attributes.duration), 0);
  const partial = !running && known.length < thoughts.length;
  // Older chats did not record the end of reasoning interrupted by a tool.
  const summary = partial ? (known.length ? 'Thought for at least ' + seconds + ' seconds' : 'Reasoning') : last.summary;
  visible.splice(position, 0, {type:'detail_single', id:'earendel-chat-reasoning', token:{
    summary, text:thoughts.map(token => token.text).filter(Boolean).join('\n\n'),
    attributes:{...last.attributes, type:partial ? 'earendel_reasoning' : 'reasoning', duration:String(seconds)}
  }});
  return visible;
}

export function reviewState(item,actor,role){
  const count=item.decisions.filter(v=>v.decision==='approve').length;
  const voted=item.decisions.some(v=>v.actor===actor);
  const pending=item.display_status==='PENDING';
  return {count,voted,pending,final:count+1===item.required_votes,
    canVote:pending&&role==='admin'&&actor!==item.requested_by&&!voted&&count<item.required_votes};
}

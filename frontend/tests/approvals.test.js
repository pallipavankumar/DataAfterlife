import {test} from 'node:test';
import assert from 'node:assert/strict';
import {reviewState} from '../src/reviewLogic.js';
import {routeHash} from '../src/api.js';
const pending={display_status:'PENDING',decisions:[],requested_by:'operator',required_votes:2};

test('approvals route and read-only identities',()=>{
  assert.equal(routeHash('#approvals').page,'approvals');
  for(const role of ['operator','auditor',undefined])assert.equal(reviewState(pending,'x',role).canVote,false);
  assert.equal(reviewState(pending,'operator','admin').canVote,false);
});
test('two distinct approvers and final decision notice',()=>{
  assert.equal(reviewState(pending,'first','admin').final,false);
  const voted={...pending,decisions:[{decision:'approve',actor:'first'}]};
  assert.equal(reviewState(voted,'first','admin').canVote,false);
  const second=reviewState(voted,'second','admin');
  assert.ok(second.canVote&&second.final);
  assert.ok(reviewState({...pending,required_votes:1},'first','admin').final);
});
test('closed and outdated requests stay read only',()=>{
  for(const display_status of ['STALE','REJECTED','QUEUED'])
    assert.equal(reviewState({...pending,display_status},'second','admin').canVote,false);
});

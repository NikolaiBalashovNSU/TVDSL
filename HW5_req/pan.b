	switch (t->back) {
	default: Uerror("bad return move");
	case  0: goto R999; /* nothing to undo */

		 /* CLAIM liveness_request_gets_ack */
;
		;
		;
		;
		
	case 5: // STATE 13
		;
		p_restor(II);
		;
		;
		goto R999;

		 /* CLAIM safety_idle_to_req */
;
		;
		;
		;
		
	case 8: // STATE 13
		;
		p_restor(II);
		;
		;
		goto R999;

		 /* CLAIM safety_ack_returns_idle */
;
		;
		;
		;
		
	case 11: // STATE 13
		;
		p_restor(II);
		;
		;
		goto R999;

		 /* CLAIM safety_no_error */
;
		
	case 12: // STATE 1
		goto R999;

	case 13: // STATE 10
		;
		p_restor(II);
		;
		;
		goto R999;

		 /* PROC RequestResponse */

	case 14: // STATE 2
		;
		now.state = trpt->bup.oval;
		;
		goto R999;
;
		;
		
	case 16: // STATE 5
		;
		now.state = trpt->bup.oval;
		;
		goto R999;
;
		
	case 17: // STATE 8
		goto R999;

	case 18: // STATE 6
		;
		now.state = trpt->bup.oval;
		;
		goto R999;

	case 19: // STATE 11
		;
		now.state = trpt->bup.oval;
		;
		goto R999;

	case 20: // STATE 16
		;
		p_restor(II);
		;
		;
		goto R999;
	}


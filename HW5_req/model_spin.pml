mtype = { idle, req, ack, error };

mtype state = idle;

active proctype RequestResponse()
{
    do
    :: atomic {
        (state == idle);
        state = req
    }

    :: atomic {
        (state == req);
        if
        :: state = req
        :: state = ack
        fi
    }

    :: atomic {
        (state == ack);
        state = idle
    }
    od
}

ltl safety_no_error {
    [] (state != error)
}

ltl safety_ack_returns_idle {
    [] ((state == ack) -> <> (state == idle))
}

ltl safety_idle_to_req {
    [] ((state == idle) -> <> (state == req))
}

ltl liveness_request_gets_ack {
    [] ((state == req) -> <> (state == ack))
}

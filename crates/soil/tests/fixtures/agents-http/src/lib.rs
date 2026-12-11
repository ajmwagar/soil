wit_bindgen::generate!({ path: "wit", world: "agents-http", generate_all });

use wasi::http::types::{IncomingRequest, ResponseOutparam};
use wasi::http::types::{Fields, OutgoingBody, OutgoingResponse};

struct Component;

impl exports::wasi::http::incoming_handler::Guest for Component {
    fn handle(request: IncomingRequest, response_out: ResponseOutparam) {
        if request.path_with_query().unwrap_or_default().starts_with("/healthz") {
            respond(response_out, 200, b"ok".to_vec());
            return;
        }
        let agents = match soil::agents::observe::agents() {
            Ok(agents) => agents,
            Err(error) => {
                let body = format!("{{\"error\":\"{error:?}\"}}").into_bytes();
                respond(response_out, 503, body);
                return;
            }
        };
        // A stable, tiny roster line: the host proof asserts the real ids are
        // present without pulling a JSON codec into the guest.
        let text = format!(
            "agents={} ids={}",
            agents.len(),
            agents.iter().map(|agent| agent.id.as_str()).collect::<Vec<_>>().join(",")
        );
        respond(response_out, 200, text.into_bytes());
    }
}

fn respond(out: ResponseOutparam, status: u16, body: Vec<u8>) {
    let headers = Fields::new();
    let response = OutgoingResponse::new(headers);
    response.set_status_code(status).expect("status");
    let outgoing = response.body().expect("body");
    ResponseOutparam::set(out, Ok(response));
    let stream = outgoing.write().expect("write");
    stream.blocking_write_and_flush(&body).expect("flush");
    drop(stream);
    OutgoingBody::finish(outgoing, None).expect("finish");
}

export!(Component);

use base64::{Engine, engine::general_purpose::STANDARD as B64};
use libsignal_protocol::*;
use pyo3::{exceptions::PyValueError, prelude::*};
use rand::Rng;
use serde_json::{Value, json};
use std::time::{SystemTime, UNIX_EPOCH};

type Checked<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn decode(value: &Value) -> Checked<Vec<u8>> {
    Ok(B64.decode(value.as_str().ok_or("field")?)?)
}

fn registration(value: &Value) -> Checked<u32> {
    let id = value["registration"].as_u64().ok_or("registration")?;
    if !(1..=16380).contains(&id) {
        return Err("registration".into());
    }
    Ok(id as u32)
}

fn identity(value: &Value) -> Checked<IdentityKey> {
    Ok(IdentityKey::decode(&decode(&value["identity"])?)?)
}

fn bundle(value: &Value) -> Checked<PreKeyBundle> {
    Ok(PreKeyBundle::new(
        registration(value)?,
        DeviceId::new(1)?,
        None,
        1.into(),
        PublicKey::deserialize(&decode(&value["signed"])?)?,
        decode(&value["signature"])?,
        1.into(),
        kem::PublicKey::deserialize(&decode(&value["kyber"])?)?,
        decode(&value["kyber_signature"])?,
        identity(value)?,
    )?)
}

fn generate() -> Checked<(String, String)> {
    let mut rng = rand::rng();
    let pair = IdentityKeyPair::generate(&mut rng);
    let registration = rng.random_range(1u32..=16380);
    let ec = KeyPair::generate(&mut rng);
    let pq = kem::KeyPair::generate(kem::KeyType::Kyber1024, &mut rng);
    let ec_sig = pair
        .private_key()
        .calculate_signature(&ec.public_key.serialize(), &mut rng)?;
    let pq_sig = pair
        .private_key()
        .calculate_signature(&pq.public_key.serialize(), &mut rng)?;
    let now = Timestamp::from_epoch_millis(
        SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as u64,
    );
    let private = json!({
        "registration": registration, "pair": B64.encode(pair.serialize()),
        "ec": B64.encode(SignedPreKeyRecord::new(1.into(), now, &ec, &ec_sig).serialize()?),
        "pq": B64.encode(KyberPreKeyRecord::new(1.into(), now, &pq, &pq_sig).serialize()?),
    });
    let public = json!({
        "registration": registration, "identity": B64.encode(pair.identity_key().serialize()),
        "signed": B64.encode(ec.public_key.serialize()), "signature": B64.encode(ec_sig),
        "kyber": B64.encode(pq.public_key.serialize()), "kyber_signature": B64.encode(pq_sig),
    });
    Ok((private.to_string(), public.to_string()))
}

async fn exchange(
    private: &str,
    peer: &str,
    session: &str,
    me: &str,
    them: &str,
    text: &str,
    encrypt: bool,
) -> Checked<(String, String)> {
    let local: Value = serde_json::from_str(private)?;
    let remote: Value = serde_json::from_str(peer)?;
    let mut rng = rand::rng();
    let pair = IdentityKeyPair::try_from(decode(&local["pair"])?.as_slice())?;
    let mut store = InMemSignalProtocolStore::new(pair, registration(&local)?)?;
    let here = ProtocolAddress::new(me.to_owned(), DeviceId::new(1)?);
    let there = ProtocolAddress::new(them.to_owned(), DeviceId::new(1)?);
    let pinned = identity(&remote)?;
    store.save_identity(&there, &pinned).await?;
    if !session.is_empty() {
        store
            .store_session(&there, &SessionRecord::deserialize(&B64.decode(session)?)?)
            .await?;
    }
    let result = if encrypt {
        if session.is_empty() {
            initiate_session(
                &there,
                &here,
                &mut store.session_store,
                &mut store.identity_store,
                &bundle(&remote)?,
                SystemTime::now(),
                &mut rng,
            )
            .await?;
        }
        let packet = message_encrypt(
            text.as_bytes(),
            &there,
            &here,
            &mut store.session_store,
            &mut store.identity_store,
            SystemTime::now(),
            &mut rng,
        )
        .await?;
        format!(
            "{}.{}",
            packet.message_type() as u8,
            B64.encode(packet.serialize())
        )
    } else {
        let (kind, wire) = text.split_once('.').ok_or("packet")?;
        let raw = B64.decode(wire)?;
        let packet = match kind {
            "3" => {
                let pre = PreKeySignalMessage::try_from(raw.as_slice())?;
                if pre.identity_key() != &pinned {
                    return Err("identity".into());
                }
                store
                    .save_signed_pre_key(
                        1.into(),
                        &SignedPreKeyRecord::deserialize(&decode(&local["ec"])?)?,
                    )
                    .await?;
                store
                    .save_kyber_pre_key(
                        1.into(),
                        &KyberPreKeyRecord::deserialize(&decode(&local["pq"])?)?,
                    )
                    .await?;
                CiphertextMessage::PreKeySignalMessage(pre)
            }
            "2" => CiphertextMessage::SignalMessage(SignalMessage::try_from(raw.as_slice())?),
            _ => return Err("type".into()),
        };
        let bytes = message_decrypt(
            &packet,
            &there,
            &here,
            &mut store.session_store,
            &mut store.identity_store,
            &mut store.pre_key_store,
            &store.signed_pre_key_store,
            &mut store.kyber_pre_key_store,
            &mut rng,
        )
        .await?;
        String::from_utf8(bytes)?
    };
    let record = store.load_session(&there).await?.ok_or("session")?;
    Ok((B64.encode(record.serialize()?), result))
}

fn generic_error(_: Box<dyn std::error::Error>) -> PyErr {
    PyValueError::new_err("Signal operation failed")
}

#[pyfunction]
fn generate_keys() -> PyResult<(String, String)> {
    generate().map_err(generic_error)
}

#[pyfunction]
fn transform(
    py: Python<'_>,
    private: &str,
    peer: &str,
    session: &str,
    me: &str,
    them: &str,
    text: &str,
    encrypt: bool,
) -> PyResult<(String, String)> {
    py.detach(|| {
        futures::executor::block_on(exchange(private, peer, session, me, them, text, encrypt))
            .map_err(generic_error)
    })
}

#[pyfunction]
fn safety_number(me: &str, mine: &str, them: &str, peer: &str) -> PyResult<String> {
    let compute = || -> Checked<String> {
        let a = identity(&serde_json::from_str(mine)?)?;
        let b = identity(&serde_json::from_str(peer)?)?;
        Ok(
            Fingerprint::new(2, 5200, me.as_bytes(), &a, them.as_bytes(), &b)
                .and_then(|fp| fp.display_string())
                .map_err(|_| "fingerprint")?,
        )
    };
    compute().map_err(generic_error)
}

#[pymodule]
fn superapp_signal(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(generate_keys, module)?)?;
    module.add_function(wrap_pyfunction!(transform, module)?)?;
    module.add_function(wrap_pyfunction!(safety_number, module)?)?;
    Ok(())
}

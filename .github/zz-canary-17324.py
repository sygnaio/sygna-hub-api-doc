import boto3,json,hashlib,gzip,botocore
ecr=boto3.client('ecr',region_name='ap-northeast-1')
REPO='zz-canary-17324'
try:
    ecr.create_repository(repositoryName=REPO,imageTagMutability='MUTABLE',imageScanningConfiguration={'scanOnPush':False})
    print("CREATED",REPO)
except ecr.exceptions.RepositoryAlreadyExistsException:
    print("EXISTS",REPO)
except Exception as e:
    print("CREATEFAIL",repr(e)[:200])
def up(data):
    dg='sha256:'+hashlib.sha256(data).hexdigest()
    ini=ecr.initiate_layer_upload(repositoryName=REPO)
    uid=ini['uploadId']; print("INITIATE_OK",uid[:24], "partSize",ini.get('partSize'))
    ecr.upload_layer_part(repositoryName=REPO,uploadId=uid,partFirstByte=0,partLastByte=len(data)-1,layerPartBlob=data)
    print("UPLOADPART_OK")
    comp=ecr.complete_layer_upload(repositoryName=REPO,uploadId=uid,layerDigests=[dg])
    dgs=comp.get('layerDigests') or [dg]
    print("COMPLETE_OK", json.dumps(comp, default=str)[:200])
    return dgs[0]
try:
    cfg=json.dumps({"architecture":"amd64","os":"linux","config":{},"rootfs":{"type":"layers","diff_ids":[]},"history":[]}).encode()
    lay=gzip.compress(b'canary17324')
    cfgd=up(cfg); layd=up(lay)
    man={"schemaVersion":2,"mediaType":"application/vnd.docker.distribution.manifest.v2+json",
         "config":{"mediaType":"application/vnd.docker.container.image.v1+json","size":len(cfg),"digest":cfgd},
         "layers":[{"mediaType":"application/vnd.docker.image.rootfs.diff.tar.gzip","size":len(lay),"digest":layd}]}
    r=ecr.put_image(repositoryName=REPO,imageTag='canary17324',imageManifest=json.dumps(man))
    print("PUTIMAGE_OK",json.dumps(r.get('image',{}).get('imageId',{}),default=str))
except botocore.exceptions.ClientError as e:
    print("PUTIMAGE_FAIL",json.dumps(e.response.get('Error',{}),default=str))
except Exception as e:
    print("CANARY_ERR",repr(e)[:300])
try:
    ecr.delete_repository(repositoryName=REPO,force=True); print("DELETED",REPO)
except Exception as e:
    print("DELFAIL",repr(e)[:150])

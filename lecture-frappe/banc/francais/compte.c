// compte.c : suites de 2 et 3 mots du lexique, lues sur l'entrée standard (une phrase par ligne). usage : compte lexique sortie
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#define HN (1u<<18)
static char *lex[60000]; static uint32_t ht[HN]; static int nl=0; static uint32_t h(const char*s,int n){uint32_t x=2166136261u;for(int i=0;i<n;i++){x^=(unsigned char)s[i];x*=16777619u;}return x&(HN-1);}
static int find(const char*s,int n){uint32_t k=h(s,n);while(ht[k]){char*w=lex[ht[k]-1];if((int)strlen(w)==n&&!memcmp(w,s,n))return ht[k]-1;k=(k+1)&(HN-1);}return -1;}
typedef struct{uint64_t k;uint32_t c;}E; static E*T2,*T3; static uint64_t M2=1ull<<26,M3=1ull<<27,n2=0,n3=0; static uint64_t mix(uint64_t x){x^=x>>33;x*=0xff51afd7ed558ccdull;x^=x>>33;x*=0xc4ceb9fe1a85ec53ull;x^=x>>33;return x;}
static void inc(E*T,uint64_t M,uint64_t*n,uint64_t k){k++;uint64_t i=mix(k)&(M-1);while(T[i].k){if(T[i].k==k){T[i].c++;return;}i=(i+1)&(M-1);}if(*n>M*3/4)return;T[i].k=k;T[i].c=1;(*n)++;}
int main(int a,char**v){char b[1<<16];FILE*f=fopen(v[1],"r");while(fgets(b,sizeof b,f)){b[strcspn(b,"\r\n")]=0;lex[nl]=strdup(b);uint32_t k=h(b,strlen(b));while(ht[k])k=(k+1)&(HN-1);ht[k]=++nl;}fclose(f);
 T2=calloc(M2,sizeof(E));T3=calloc(M3,sizeof(E));uint64_t*u=calloc(nl,8),lines=0,words=0;static char L[1<<20];
 while(fgets(L,sizeof L,stdin)){lines++;unsigned char*s=(unsigned char*)L;char w[256];int n=0;int p1=-1,p2=-1;
  for(;;){unsigned c=*s;int end=0,brk=0;if(c>='A'&&c<='Z'){w[n++]=c+32;s++;}else if(c>='a'&&c<='z'){w[n++]=c;s++;}else if(c==0xC3){unsigned d=s[1];if(d>=0x80&&d<=0x9E&&d!=0x97)d+=0x20;w[n++]=0xC3;w[n++]=d;s+=2;}else if(c==0xC5&&(s[1]==0x93||s[1]==0x92)){w[n++]=0xC5;w[n++]=0x93;s+=2;}
   else if(c=='\''||(c==0xE2&&s[1]==0x80&&s[2]==0x99)){if(n)w[n++]='\'';s+=c=='\''?1:3;end=1;if(n==0)end=0;/* aujourd'hui, quelqu'un, etc. */ if(n==9&&!memcmp(w,"aujourd'",8))end=0;if(n>=7&&!memcmp(w,"aujourd",7))end=0;}
   else if(c==' '){s++;end=1;}else if(c==0||c=='\n'){end=2;}else{s++;end=1;if(c=='.'||c=='!'||c=='?'||c==';'||c==':'||c=='('||c==')'||c=='"'||c=='|')brk=1;else if(c>='0'&&c<='9')brk=1;}
   if(n>200){n=0;p1=p2=-1;}
   if(end&&n){int id=find(w,n);if(id>=0){u[id]++;words++;if(p1>=0){inc(T2,M2,&n2,(uint64_t)p1*65536+id);if(p2>=0)inc(T3,M3,&n3,((uint64_t)p2*65536+p1)*65536+id);}}p2=p1;p1=id;if(id<0)p2=-1;n=0;}
   if(brk){p1=p2=-1;} if(end==2)break;}
 }
 fprintf(stderr,"%lu phrases %lu mots %lu paires %lu triplets\n",lines,words,n2,n3);snprintf(b,sizeof b,"%s.1",v[2]);f=fopen(b,"w");for(int i=0;i<nl;i++)fprintf(f,"%s\t%lu\n",lex[i],u[i]);fclose(f);
 snprintf(b,sizeof b,"%s.2",v[2]);f=fopen(b,"w");for(uint64_t i=0;i<M2;i++)if(T2[i].c>=5){uint64_t k=T2[i].k-1;fprintf(f,"%s %s\t%u\n",lex[k>>16],lex[k&65535],T2[i].c);}fclose(f);
 snprintf(b,sizeof b,"%s.3",v[2]);f=fopen(b,"w");for(uint64_t i=0;i<M3;i++)if(T3[i].c>=8){uint64_t k=T3[i].k-1;fprintf(f,"%s %s %s\t%u\n",lex[k>>32],lex[(k>>16)&65535],lex[k&65535],T3[i].c);}fclose(f);return 0;}
